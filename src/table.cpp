#include "table.h"

#include <crc32c/crc32c.h>

#include <algorithm>
#include <utility>

#include "coding.h"

namespace lsm {
namespace {

constexpr std::size_t kFooterSize = 24;
constexpr std::size_t kChecksumSize = 4;
// Change the last digits whenever the format changes, so that old and new
// versions of the engine don't misread each other's files.
constexpr std::string_view kFormatMarker = "LSMTBL01";

std::uint32_t Checksum(std::string_view data) {
  return crc32c::Crc32c(data.data(), data.size());
}

Status Damaged(const std::string& what) {
  return Status::Error("damaged table: " + what);
}

}  // namespace

Status TableBuilder::Add(const Entry& entry) {
  if (has_last_ &&
      !IsBefore(last_key_, last_sequence_, entry.key, entry.sequence)) {
    return Status::Error("table entries are out of order");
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
  std::string footer;
  PutFixed64(footer, offset_);
  PutFixed32(footer, static_cast<std::uint32_t>(index_.size()));
  PutFixed32(footer, Checksum(index_));
  footer += kFormatMarker;

  std::error_code error = file_.Append(index_ + footer);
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
  std::uint64_t index_offset = 0;
  std::uint32_t index_size = 0;
  std::uint32_t index_checksum = 0;
  if (!GetFixed64(footer, index_offset) || !GetFixed32(footer, index_size) ||
      !GetFixed32(footer, index_checksum) || footer != kFormatMarker) {
    return Damaged("no valid ending");
  }
  const std::uint64_t before_footer = file_size - kFooterSize;
  if (index_offset > before_footer ||
      index_size != before_footer - index_offset) {
    return Damaged("wrong size");
  }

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
        block.size < kChecksumSize || block.offset > index_offset ||
        block.size > index_offset - block.offset) {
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
  if (const std::error_code error =
          file_->Read(block->offset, block->size, data)) {
    return Status::Error("can't read table: " + error.message());
  }
  std::string_view entries = data;
  std::string_view stored = entries.substr(entries.size() - kChecksumSize);
  entries.remove_suffix(kChecksumSize);
  std::uint32_t checksum = 0;
  if (!GetFixed32(stored, checksum) || Checksum(entries) != checksum) {
    return Damaged("bad " + where);
  }

  while (!entries.empty()) {
    const auto type = static_cast<EntryType>(entries.front());
    entries.remove_prefix(1);
    std::uint64_t sequence = 0;
    std::string_view entry_key;
    std::string_view value;
    if ((type != EntryType::kValue && type != EntryType::kTombstone) ||
        !GetFixed64(entries, sequence) || !GetString(entries, entry_key) ||
        !GetString(entries, value)) {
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

}  // namespace lsm
