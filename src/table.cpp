#include "table.h"

#include <crc32c/crc32c.h>

#include <algorithm>
#include <utility>

#include "bloom.h"
#include "coding.h"

namespace lsm {
namespace {

constexpr std::size_t kFooterSize = 40;
constexpr std::size_t kChecksumSize = 4;
// Change the last digits whenever the format changes, so that old and new
// versions of the engine don't misread each other's files.
constexpr std::string_view kFormatMarker = "LSMTBL03";

std::uint32_t Checksum(std::string_view data) {
  return crc32c::Crc32c(data.data(), data.size());
}

Status Damaged(const std::string& what) {
  return Status::Error("damaged table: " + what);
}

// Read one entry from the front of `entries`, pointing into its bytes.
bool ParseEntry(std::string_view& entries, EntryType& type,
                std::uint64_t& sequence, std::string_view& key,
                std::string_view& value) {
  if (entries.empty()) return false;
  type = static_cast<EntryType>(entries.front());
  entries.remove_prefix(1);
  return (type == EntryType::kValue || type == EntryType::kTombstone) &&
         GetFixed64(entries, sequence) && GetString(entries, key) &&
         GetString(entries, value);
}

}  // namespace

// Reads the blocks one after another, holding one block's entries at a time.
class Table::Iterator final : public EntryIterator {
 public:
  explicit Iterator(const Table& table) : table_(table) {}

  void SeekToFirst() override { Load(0); }
  void Seek(std::string_view key) override {
    // The first block whose last key isn't before `key`.
    const auto block = std::partition_point(
        table_.blocks_.begin(), table_.blocks_.end(),
        [&](const Block& candidate) { return candidate.last_key < key; });
    Load(static_cast<std::size_t>(block - table_.blocks_.begin()));
    while (Valid() && entry().key < key) Next();
  }
  void Next() override {
    if (++position_ == entries_.size()) Load(block_ + 1);
  }
  bool Valid() const override { return position_ < entries_.size(); }
  const Entry& entry() const override { return entries_[position_]; }
  Status status() const override { return status_; }

 private:
  void Load(std::size_t block) {
    block_ = block;
    position_ = 0;
    entries_.clear();
    if (block_ >= table_.blocks_.size()) return;
    const Block& info = table_.blocks_[block_];
    std::string data;
    std::string_view entries;
    status_ = table_.ReadBlock(info, data, entries);
    while (status_.ok() && !entries.empty()) {
      Entry entry;
      std::string_view key;
      std::string_view value;
      if (!ParseEntry(entries, entry.type, entry.sequence, key, value)) {
        status_ = Damaged("unreadable block at byte " +
                          std::to_string(info.offset));
        break;
      }
      entry.key = key;
      entry.value = value;
      entries_.push_back(std::move(entry));
    }
    // Every block ends where the index says it does.
    if (status_.ok() &&
        (entries_.empty() || entries_.back().key != info.last_key ||
         entries_.back().sequence != info.last_sequence)) {
      status_ = Damaged("index doesn't match block at byte " +
                        std::to_string(info.offset));
    }
    if (!status_.ok()) entries_.clear();
  }

  const Table& table_;
  std::size_t block_ = 0;
  std::vector<Entry> entries_;
  std::size_t position_ = 0;
  Status status_ = Status::Ok();
};

std::unique_ptr<EntryIterator> Table::NewIterator() const {
  return std::make_unique<Iterator>(*this);
}

Status TableBuilder::Add(const Entry& entry) {
  if (has_last_ &&
      !IsBefore(last_key_, last_sequence_, entry.key, entry.sequence)) {
    return Status::Error("table entries are out of order");
  }
  // Versions of a key are next to each other, so this adds each key once.
  if (!has_last_ || entry.key != last_key_) {
    key_hashes_.push_back(BloomHash(entry.key));
    // Keys sharing a prefix are next to each other too, so a prefix is new
    // unless the key before had it.
    const std::string_view key = entry.key;
    for (std::size_t slash = key.find('/'); slash != std::string_view::npos;
         slash = key.find('/', slash + 1)) {
      const std::string_view prefix = key.substr(0, slash + 1);
      if (!has_last_ || !std::string_view(last_key_).starts_with(prefix)) {
        key_hashes_.push_back(BloomHash(prefix));
      }
    }
  }
  has_last_ = true;
  last_key_ = entry.key;
  last_sequence_ = entry.sequence;

  block_.push_back(static_cast<char>(entry.type));
  PutFixed64(block_, entry.sequence);
  PutString(block_, entry.key);
  PutString(block_, entry.value);
  return block_.size() >= block_size_ ? FinishBlock() : Status::Ok();
}

Status TableBuilder::FinishBlock() {
  PutFixed32(block_, Checksum(block_));

  PutString(index_, last_key_);
  PutFixed64(index_, last_sequence_);
  PutFixed64(index_, offset_);
  PutFixed32(index_, static_cast<std::uint32_t>(block_.size()));

  if (const std::error_code error = file_.Append(block_)) {
    return Status::Error("can't write table: " + error.message());
  }
  offset_ += block_.size();
  block_.clear();
  return Status::Ok();
}

Status TableBuilder::Finish() {
  if (!block_.empty()) {
    if (Status status = FinishBlock(); !status.ok()) return status;
  }
  const std::string filter = BuildBloomFilter(key_hashes_);
  std::string footer;
  PutFixed64(footer, offset_);
  PutFixed32(footer, static_cast<std::uint32_t>(filter.size()));
  PutFixed32(footer, Checksum(filter));
  PutFixed64(footer, offset_ + filter.size());
  PutFixed32(footer, static_cast<std::uint32_t>(index_.size()));
  PutFixed32(footer, Checksum(index_));
  footer += kFormatMarker;

  std::error_code error = file_.Append(filter + index_ + footer);
  if (!error) error = file_.Sync();
  if (error) return Status::Error("can't write table: " + error.message());
  return Status::Ok();
}

Status Table::Open(std::unique_ptr<RandomAccessFile> file,
                   std::unique_ptr<Table>& table) {
  std::unique_ptr<Table> opened(new Table(std::move(file)));
  const std::uint64_t file_size = opened->file_->Size();
  if (file_size < kFooterSize) return Damaged("too short");

  std::string data;
  std::error_code error =
      opened->file_->Read(file_size - kFooterSize, kFooterSize, data);
  if (error) return Status::Error("can't read table: " + error.message());
  std::string_view footer = data;
  std::uint64_t filter_offset = 0;
  std::uint32_t filter_size = 0;
  std::uint32_t filter_checksum = 0;
  std::uint64_t index_offset = 0;
  std::uint32_t index_size = 0;
  std::uint32_t index_checksum = 0;
  if (!GetFixed64(footer, filter_offset) || !GetFixed32(footer, filter_size) ||
      !GetFixed32(footer, filter_checksum) ||
      !GetFixed64(footer, index_offset) || !GetFixed32(footer, index_size) ||
      !GetFixed32(footer, index_checksum)) {
    return Damaged("no valid ending");
  }
  if (footer != kFormatMarker) {
    // An older format, or not a table at all.
    return Damaged("unknown format");
  }
  // The filter, index and footer follow each other to the end of the file.
  const std::uint64_t before_footer = file_size - kFooterSize;
  if (index_offset > before_footer ||
      index_size != before_footer - index_offset ||
      filter_offset > index_offset ||
      filter_size != index_offset - filter_offset) {
    return Damaged("wrong size");
  }

  error = opened->file_->Read(filter_offset, filter_size, opened->filter_);
  if (error) return Status::Error("can't read table: " + error.message());
  if (Checksum(opened->filter_) != filter_checksum) return Damaged("bad filter");

  std::string index_data;
  error = opened->file_->Read(index_offset, index_size, index_data);
  if (error) return Status::Error("can't read table: " + error.message());
  if (Checksum(index_data) != index_checksum) return Damaged("bad index");

  std::string_view index = index_data;
  while (!index.empty()) {
    Block block;
    std::string_view last_key;
    if (!GetString(index, last_key) ||
        !GetFixed64(index, block.last_sequence) ||
        !GetFixed64(index, block.offset) || !GetFixed32(index, block.size) ||
        block.size < kChecksumSize || block.offset > filter_offset ||
        block.size > filter_offset - block.offset) {
      return Damaged("unreadable index");
    }
    block.last_key = last_key;
    opened->blocks_.push_back(std::move(block));
  }
  table = std::move(opened);
  return Status::Ok();
}

Status Table::Find(std::string_view key, std::uint64_t max_sequence,
                   std::optional<Entry>& result) const {
  result.reset();
  if (!BloomMayContain(filter_, key)) return Status::Ok();
  // The first block that doesn't end before the position we want is the only
  // one that can contain it.
  const auto block = std::partition_point(
      blocks_.begin(), blocks_.end(), [&](const Block& candidate) {
        return IsBefore(candidate.last_key, candidate.last_sequence, key,
                        max_sequence);
      });
  if (block == blocks_.end()) return Status::Ok();

  const std::string where = "block at byte " + std::to_string(block->offset);
  std::string data;
  std::string_view entries;
  if (Status status = ReadBlock(*block, data, entries); !status.ok()) {
    return status;
  }
  while (!entries.empty()) {
    EntryType type = EntryType::kValue;
    std::uint64_t sequence = 0;
    std::string_view entry_key;
    std::string_view value;
    if (!ParseEntry(entries, type, sequence, entry_key, value)) {
      return Damaged("unreadable " + where);
    }
    if (IsBefore(entry_key, sequence, key, max_sequence)) continue;
    if (entry_key == key) {
      result = Entry{std::string(entry_key), sequence, type,
                     std::string(value)};
    }
    return Status::Ok();
  }
  // The index said this block reaches the position we want.
  return Damaged("index doesn't match " + where);
}

Status Table::ReadBlock(const Block& block, std::string& data,
                        std::string_view& entries) const {
  if (const std::error_code error =
          file_->Read(block.offset, block.size, data)) {
    return Status::Error("can't read table: " + error.message());
  }
  entries = data;
  std::string_view stored = entries.substr(entries.size() - kChecksumSize);
  entries.remove_suffix(kChecksumSize);
  std::uint32_t checksum = 0;
  if (!GetFixed32(stored, checksum) || Checksum(entries) != checksum) {
    return Damaged("bad block at byte " + std::to_string(block.offset));
  }
  return Status::Ok();
}

bool Table::MayHave(std::string_view key) const {
  return BloomMayContain(filter_, key);
}

bool Table::MayHavePrefix(std::string_view prefix) const {
  return BloomMayContain(filter_, prefix);
}

Status Table::FindVersions(std::string_view key,
                           std::vector<Entry>& versions) const {
  if (!BloomMayContain(filter_, key)) return Status::Ok();
  // The newest version is in the first block that doesn't end before it.
  // Older versions follow it, possibly into the next blocks.
  auto block = std::partition_point(
      blocks_.begin(), blocks_.end(), [&](const Block& candidate) {
        return candidate.last_key < key;
      });
  for (; block != blocks_.end(); ++block) {
    std::string data;
    std::string_view entries;
    if (Status status = ReadBlock(*block, data, entries); !status.ok()) {
      return status;
    }
    while (!entries.empty()) {
      EntryType type = EntryType::kValue;
      std::uint64_t sequence = 0;
      std::string_view entry_key;
      std::string_view value;
      if (!ParseEntry(entries, type, sequence, entry_key, value)) {
        return Damaged("unreadable block at byte " +
                       std::to_string(block->offset));
      }
      if (entry_key < key) continue;
      if (entry_key > key) return Status::Ok();
      versions.push_back(
          Entry{std::string(entry_key), sequence, type, std::string(value)});
    }
  }
  return Status::Ok();
}

}  // namespace lsm
