#include "table.h"

#include <gtest/gtest.h>

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <limits>
#include <memory>
#include <optional>
#include <random>
#include <string>
#include <string_view>
#include <system_error>
#include <vector>

#include "files.h"
#include "skip_list.h"

namespace lsm {
namespace {

constexpr std::uint64_t kNewest = std::numeric_limits<std::uint64_t>::max();

// Files kept in memory, so tests can damage them and count what is read.
class MemoryWriter final : public WritableFile {
 public:
  std::error_code Append(std::string_view data) override {
    contents += data;
    return error;
  }
  std::error_code Sync() override {
    synced_size = contents.size();
    return {};
  }
  std::string contents;
  std::size_t synced_size = 0;
  std::error_code error;
};

class MemoryReader final : public RandomAccessFile {
 public:
  explicit MemoryReader(std::string contents, std::size_t* bytes_read = nullptr)
      : contents_(std::move(contents)), bytes_read_(bytes_read) {}
  std::uint64_t Size() const override { return contents_.size(); }
  std::error_code Read(std::uint64_t offset, std::size_t size,
                       std::string& data) const override {
    if (offset > contents_.size() || size > contents_.size() - offset) {
      return std::make_error_code(std::errc::io_error);
    }
    if (bytes_read_ != nullptr) *bytes_read_ += size;
    data = contents_.substr(static_cast<std::size_t>(offset), size);
    return {};
  }

 private:
  std::string contents_;
  std::size_t* bytes_read_;
};

std::string Build(const std::vector<Entry>& entries,
                  std::size_t block_size = TableBuilder::kDefaultBlockSize) {
  MemoryWriter file;
  TableBuilder builder(file, block_size);
  for (const Entry& entry : entries) EXPECT_TRUE(builder.Add(entry).ok());
  EXPECT_TRUE(builder.Finish().ok());
  EXPECT_EQ(file.synced_size, file.contents.size());
  return file.contents;
}

std::unique_ptr<Table> OpenOrFail(std::string contents) {
  std::unique_ptr<Table> table;
  const Status status = Table::Open(
      std::make_unique<MemoryReader>(std::move(contents)), table);
  EXPECT_TRUE(status.ok()) << status.message();
  return table;
}

// With tiny blocks, the versions of "bug" are spread over several blocks.
const std::vector<Entry> kEntries = {
    {"", 4, EntryType::kValue, "empty key"},
    {"bug", 30, EntryType::kTombstone, ""},
    {"bug", 20, EntryType::kValue, "fixed"},
    {"bug", 10, EntryType::kValue, "open"},
    {std::string("z\x00\xff", 3), 5, EntryType::kValue, ""},
};

TEST(Table, FindsEachVersionAsOfItsTime) {
  for (const std::size_t block_size : {1, 40, 4096}) {
    SCOPED_TRACE(block_size);
    const auto table = OpenOrFail(Build(kEntries, block_size));
    std::optional<Entry> found;
    const auto find = [&](std::string_view key, std::uint64_t at) {
      const Status status = table->Find(key, at, found);
      EXPECT_TRUE(status.ok()) << status.message();
      return found ? std::optional(found->sequence) : std::nullopt;
    };
    EXPECT_EQ(find("bug", 9), std::nullopt);
    EXPECT_EQ(find("bug", 10), 10u);
    EXPECT_EQ(find("bug", 19), 10u);
    EXPECT_EQ(found->value, "open");
    EXPECT_EQ(find("bug", 20), 20u);
    EXPECT_EQ(find("bug", kNewest), 30u);
    EXPECT_EQ(found->type, EntryType::kTombstone);
    EXPECT_EQ(find("", kNewest), 4u);
    EXPECT_EQ(find(std::string_view("z\x00\xff", 3), kNewest), 5u);
    EXPECT_EQ(find("bu", kNewest), std::nullopt);
    EXPECT_EQ(find("bugs", kNewest), std::nullopt);
    EXPECT_EQ(find("zz", kNewest), std::nullopt);
  }
}

// Every entry in order, or an error. Never fewer entries without one.
Status ReadAll(const Table& table, std::vector<Entry>& entries) {
  entries.clear();
  const auto it = table.NewIterator();
  for (it->SeekToFirst(); it->Valid(); it->Next()) {
    entries.push_back(it->entry());
  }
  return it->status();
}

bool Same(const std::vector<Entry>& a, const std::vector<Entry>& b) {
  if (a.size() != b.size()) return false;
  for (std::size_t i = 0; i < a.size(); ++i) {
    if (a[i].key != b[i].key || a[i].sequence != b[i].sequence ||
        a[i].type != b[i].type || a[i].value != b[i].value) {
      return false;
    }
  }
  return true;
}

TEST(Table, FindsEveryVersionOfAKey) {
  for (const std::size_t block_size : {1, 40, 4096}) {
    SCOPED_TRACE(block_size);
    const auto table = OpenOrFail(Build(kEntries, block_size));
    std::vector<Entry> versions;
    ASSERT_TRUE(table->FindVersions("bug", versions).ok());
    ASSERT_EQ(versions.size(), 3u);
    EXPECT_EQ(versions[0].sequence, 30u);
    EXPECT_EQ(versions[1].value, "fixed");
    EXPECT_EQ(versions[2].value, "open");
    versions.clear();
    ASSERT_TRUE(table->FindVersions("", versions).ok());
    EXPECT_EQ(versions.size(), 1u);
    for (const std::string key : {"bu", "bugs", "zz"}) {
      versions.clear();
      ASSERT_TRUE(table->FindVersions(key, versions).ok());
      EXPECT_TRUE(versions.empty()) << key;
    }
  }
}

TEST(Table, SeeksToTheFirstKeyAtOrAfter) {
  for (const std::size_t block_size : {1, 40, 4096}) {
    SCOPED_TRACE(block_size);
    const auto table = OpenOrFail(Build(kEntries, block_size));
    const auto it = table->NewIterator();
    it->Seek("b");
    ASSERT_TRUE(it->Valid());
    EXPECT_EQ(it->entry().key, "bug");
    EXPECT_EQ(it->entry().sequence, 30u);
    it->Seek("bug");
    ASSERT_TRUE(it->Valid());
    EXPECT_EQ(it->entry().sequence, 30u);
    it->Seek("buh");
    ASSERT_TRUE(it->Valid());
    EXPECT_EQ(it->entry().key, std::string("z\x00\xff", 3));
    it->Seek("zz");
    EXPECT_FALSE(it->Valid());
    EXPECT_TRUE(it->status().ok());
    it->Seek("");
    ASSERT_TRUE(it->Valid());
    EXPECT_EQ(it->entry().key, "");
  }
}

TEST(Table, AnEmptyTableFindsNothing) {
  const auto table = OpenOrFail(Build({}));
  std::optional<Entry> found;
  EXPECT_TRUE(table->Find("a", kNewest, found).ok());
  EXPECT_FALSE(found);
  std::vector<Entry> entries;
  EXPECT_TRUE(ReadAll(*table, entries).ok());
  EXPECT_TRUE(entries.empty());
}

TEST(Table, ReadsEveryEntryInOrder) {
  for (const std::size_t block_size : {1, 40, 4096}) {
    SCOPED_TRACE(block_size);
    const auto table = OpenOrFail(Build(kEntries, block_size));
    std::vector<Entry> entries;
    ASSERT_TRUE(ReadAll(*table, entries).ok());
    EXPECT_TRUE(Same(entries, kEntries));
    // Starting again gives the same.
    ASSERT_TRUE(ReadAll(*table, entries).ok());
    EXPECT_TRUE(Same(entries, kEntries));
  }
}

// Write a skip list out as a table, as a flush will, and check that both give
// the same answers.
TEST(Table, MatchesTheSkipListItCameFrom) {
  std::mt19937 random(99);
  const auto random_key = [&] { return std::to_string(random() % 3000); };
  SkipList list;
  constexpr std::uint64_t kWrites = 20000;
  for (std::uint64_t sequence = 1; sequence <= kWrites; ++sequence) {
    const bool deleted = random() % 5 == 0;
    list.Insert({random_key(), sequence,
                 deleted ? EntryType::kTombstone : EntryType::kValue,
                 deleted ? "" : std::string(random() % 100, 'v')});
  }

  std::vector<Entry> entries;
  SkipList::Iterator it(list);
  for (it.SeekToFirst(); it.Valid(); it.Next()) entries.push_back(it.entry());
  const std::string contents = Build(entries);
  std::vector<Entry> read;
  ASSERT_TRUE(ReadAll(*OpenOrFail(contents), read).ok());
  EXPECT_TRUE(Same(read, entries));

  std::size_t bytes_read = 0;
  std::unique_ptr<Table> table;
  ASSERT_TRUE(
      Table::Open(std::make_unique<MemoryReader>(contents, &bytes_read), table)
          .ok());
  bytes_read = 0;
  constexpr int kLookups = 20000;
  for (int i = 0; i < kLookups; ++i) {
    const std::string key = random_key();
    const std::uint64_t at = random() % (kWrites + 2);
    const Entry* const expected = list.Find(key, at);
    std::optional<Entry> found;
    ASSERT_TRUE(table->Find(key, at, found).ok());
    ASSERT_EQ(found.has_value(), expected != nullptr);
    if (expected == nullptr) continue;
    EXPECT_EQ(found->key, expected->key);
    EXPECT_EQ(found->sequence, expected->sequence);
    EXPECT_EQ(found->type, expected->type);
    EXPECT_EQ(found->value, expected->value);
  }
  // A lookup reads one block, not the whole file.
  EXPECT_GT(contents.size(), 1000000u);
  EXPECT_LT(bytes_read / kLookups, 5000u);
}

// Keys that aren't in the table are ruled out by its filter, without reading
// any block.
TEST(Table, MissingKeysAreSkippedWithoutReading) {
  std::vector<Entry> entries;
  for (int i = 0; i < 10000; ++i) {
    entries.push_back({"key" + std::to_string(i + 100000), 1, EntryType::kValue,
                       std::string(50, 'v')});
  }
  std::sort(entries.begin(), entries.end(), [](const Entry& a, const Entry& b) {
    return IsBefore(a.key, a.sequence, b.key, b.sequence);
  });
  std::size_t bytes_read = 0;
  std::unique_ptr<Table> table;
  ASSERT_TRUE(Table::Open(std::make_unique<MemoryReader>(Build(entries),
                                                         &bytes_read),
                          table)
                  .ok());
  bytes_read = 0;
  int blocks_read = 0;
  constexpr int kLookups = 10000;
  for (int i = 0; i < kLookups; ++i) {
    const std::size_t before = bytes_read;
    std::optional<Entry> found;
    // Inside the table's key range, so only the filter can rule them out.
    ASSERT_TRUE(table->Find("key" + std::to_string(i + 100000) + "x", kNewest,
                            found)
                    .ok());
    EXPECT_FALSE(found);
    if (bytes_read > before) ++blocks_read;
  }
  EXPECT_LT(blocks_read, kLookups * 2 / 100) << blocks_read;
}

// The marker in the footer names the format, so a table from an older build
// is refused rather than misread.
// Version 2 had no prefixes in its filter, so scans would skip it wrongly.
TEST(Table, RefusesAnOlderFormat) {
  for (const std::string marker : {"LSMTBL01", "LSMTBL02"}) {
    std::string contents = Build(kEntries);
    contents.replace(contents.size() - 8, 8, marker);
    std::unique_ptr<Table> table;
    const Status status =
        Table::Open(std::make_unique<MemoryReader>(contents), table);
    EXPECT_FALSE(status.ok()) << marker;
    EXPECT_NE(status.message().find("unknown format"), std::string::npos);
  }
}

TEST(Table, FilterCoversEveryPrefixEndingInSlash) {
  std::vector<Entry> entries;
  std::uint64_t sequence = 1;
  for (int word = 0; word < 300; ++word) {
    for (int id = 0; id < 3; ++id) {
      entries.push_back({"idx/debug/w" + std::to_string(word) + "/" +
                             std::to_string(id),
                         sequence++, EntryType::kValue, ""});
    }
  }
  entries.push_back({"x", sequence++, EntryType::kValue, ""});
  std::sort(entries.begin(), entries.end(), [](const Entry& a, const Entry& b) {
    return IsBefore(a.key, a.sequence, b.key, b.sequence);
  });
  const auto table = OpenOrFail(Build(entries));
  // Never a wrong "no".
  EXPECT_TRUE(table->MayHavePrefix("idx/"));
  EXPECT_TRUE(table->MayHavePrefix("idx/debug/"));
  for (int word = 0; word < 300; ++word) {
    EXPECT_TRUE(table->MayHavePrefix("idx/debug/w" + std::to_string(word) + "/"));
  }
  // Rarely a wrong "yes": the filter aims for about 1%.
  int wrong = 0;
  for (int word = 300; word < 2300; ++word) {
    wrong += table->MayHavePrefix("idx/debug/w" + std::to_string(word) + "/");
  }
  EXPECT_LT(wrong, 60);
}

TEST(Table, RejectsEntriesOutOfOrder) {
  const Entry entry{"b", 5, EntryType::kValue, ""};
  for (const Entry& next : {Entry{"a", 9, EntryType::kValue, ""},
                            Entry{"b", 6, EntryType::kValue, ""}, entry}) {
    MemoryWriter file;
    TableBuilder builder(file);
    ASSERT_TRUE(builder.Add(entry).ok());
    EXPECT_FALSE(builder.Add(next).ok());
  }
}

TEST(Table, ReportsAFailedWrite) {
  MemoryWriter file;
  file.error = std::make_error_code(std::errc::no_space_on_device);
  TableBuilder builder(file);
  ASSERT_TRUE(builder.Add(kEntries[0]).ok());
  EXPECT_FALSE(builder.Finish().ok());
}

TEST(Table, ACutOffTableNeverOpens) {
  const std::string contents = Build(kEntries, 40);
  for (std::size_t size = 0; size < contents.size(); ++size) {
    SCOPED_TRACE(size);
    std::unique_ptr<Table> table;
    EXPECT_FALSE(
        Table::Open(std::make_unique<MemoryReader>(contents.substr(0, size)),
                    table)
            .ok());
    EXPECT_EQ(table, nullptr);
  }
}

// Flip every bit in turn. Each one must be noticed, either when opening or by
// the lookups and reads that touch that block. None may give a wrong answer.
TEST(Table, DamageIsAlwaysReported) {
  const std::string contents = Build(kEntries, 40);
  for (std::size_t bit = 0; bit < contents.size() * 8; ++bit) {
    SCOPED_TRACE(bit);
    std::string damaged = contents;
    damaged[bit / 8] = static_cast<char>(damaged[bit / 8] ^ (1 << (bit % 8)));
    std::unique_ptr<Table> table;
    if (!Table::Open(std::make_unique<MemoryReader>(damaged), table).ok()) {
      continue;
    }
    int errors = 0;
    for (const Entry& entry : kEntries) {
      std::optional<Entry> found;
      if (!table->Find(entry.key, entry.sequence, found).ok()) {
        ++errors;
        continue;
      }
      ASSERT_TRUE(found);
      EXPECT_EQ(found->key, entry.key);
      EXPECT_EQ(found->value, entry.value);
      EXPECT_EQ(found->type, entry.type);
    }
    EXPECT_GT(errors, 0);

    std::vector<Entry> entries;
    EXPECT_FALSE(ReadAll(*table, entries).ok());

    // Each key's versions come back whole, or as an error.
    for (const Entry& entry : kEntries) {
      std::vector<Entry> versions;
      if (!table->FindVersions(entry.key, versions).ok()) continue;
      EXPECT_TRUE(std::any_of(versions.begin(), versions.end(),
                              [&](const Entry& version) {
                                return version.sequence == entry.sequence &&
                                       version.value == entry.value;
                              }));
    }
  }
}

TEST(Table, WorksWithARealFile) {
  const auto path =
      std::filesystem::path(testing::TempDir()) / "lsm_table_test.sst";
  std::filesystem::remove(path);
  {
    std::unique_ptr<WritableFile> file;
    ASSERT_FALSE(CreateWritableFile(path, file));
    TableBuilder builder(*file, 40);
    for (const Entry& entry : kEntries) ASSERT_TRUE(builder.Add(entry).ok());
    ASSERT_TRUE(builder.Finish().ok());
  }
  {
    std::unique_ptr<RandomAccessFile> file;
    ASSERT_FALSE(OpenRandomAccessFile(path, file));
    EXPECT_EQ(file->Size(), std::filesystem::file_size(path));
    std::string data;
    EXPECT_TRUE(file->Read(file->Size() - 1, 2, data));  // Past the end.
    std::unique_ptr<Table> table;
    ASSERT_TRUE(Table::Open(std::move(file), table).ok());
    std::optional<Entry> found;
    ASSERT_TRUE(table->Find("bug", 25, found).ok());
    ASSERT_TRUE(found);
    EXPECT_EQ(found->value, "fixed");
  }
  std::filesystem::remove(path);

  std::unique_ptr<RandomAccessFile> missing;
  EXPECT_TRUE(OpenRandomAccessFile(path, missing));
}

}  // namespace
}  // namespace lsm
