// Sorted tables (SSTables): files of sorted entries that never change once
// written.
//
//   data blocks | bloom filter | index | footer
//
// A data block holds about 4 KB of entries, followed by their checksum. The
// index holds the last position in each block and where that block is. The
// bloom filter (see bloom.h) covers every key, and every start of a key that
// ends in '/': for "idx/debug/race/7", also "idx/", "idx/debug/" and
// "idx/debug/race/". Both are kept in memory, so finding a key reads a single
// block, or none when the filter rules it out, and a scan of a prefix ending
// in '/' can skip the table the same way.
//
// An entry is stored as:
//
//   type (1 byte) | sequence number (8) | key length (4) | key
//                 | value length (4) | value
//
// and an index entry as:
//
//   last key length (4) | last key | last sequence number (8)
//                       | block offset (8) | block size (4)
//
// The footer is a fixed size, so it can be found from the end of the file:
//
//   filter offset (8) | filter size (4) | filter checksum (4)
//   | index offset (8) | index size (4) | index checksum (4) | format marker (8)
#pragma once

#include <cstddef>
#include <cstdint>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "entry.h"
#include "files.h"
#include "iterator.h"
#include "status.h"

namespace lsm {

class TableBuilder {
 public:
  static constexpr std::size_t kDefaultBlockSize = 4096;

  // Write a table to `file`, which must be empty and outlive the builder.
  explicit TableBuilder(WritableFile& file,
                        std::size_t block_size = kDefaultBlockSize)
      : file_(file), block_size_(block_size) {}

  // Entries must be added in sorted order.
  Status Add(const Entry& entry);

  // Complete the table. Success means all of it is on disk. Until then, the
  // file is not a usable table.
  Status Finish();

  // Roughly how big the file is so far, without the filter and index.
  std::uint64_t FileSize() const { return offset_ + block_.size(); }

 private:
  Status FinishBlock();

  WritableFile& file_;
  const std::size_t block_size_;
  std::uint64_t offset_ = 0;
  std::string block_;
  std::string index_;
  std::vector<std::uint64_t> key_hashes_;  // For the filter.
  bool has_last_ = false;
  std::string last_key_;
  std::uint64_t last_sequence_ = 0;
};

// Safe to use from several threads.
class Table {
 public:
  static Status Open(std::unique_ptr<RandomAccessFile> file,
                     std::unique_ptr<Table>& table);

  // Find the newest version of `key` whose sequence number is at most
  // `max_sequence`. Like SkipList::Find, this can be a tombstone.
  //
  // Damage is an error, never "not found": the key may well have been there.
  Status Find(std::string_view key, std::uint64_t max_sequence,
              std::optional<Entry>& result) const;

  // False if `key` is not in the table. True means it probably is. Find
  // checks this itself; it is here to explain reads.
  bool MayHave(std::string_view key) const;

  // False if no key starts with `prefix`, which must end in '/'. True means
  // one probably does.
  bool MayHavePrefix(std::string_view prefix) const;

  // Append every version of `key` to `versions`, newest first. Damage is an
  // error, as with Find.
  Status FindVersions(std::string_view key, std::vector<Entry>& versions) const;

  // Every entry, in order. The table must outlive the iterator.
  std::unique_ptr<EntryIterator> NewIterator() const;

 private:
  class Iterator;

  struct Block {
    std::string last_key;
    std::uint64_t last_sequence;
    std::uint64_t offset;
    std::uint32_t size;
  };

  explicit Table(std::unique_ptr<RandomAccessFile> file)
      : file_(std::move(file)) {}

  // Read a block and check it. `entries` points into `data`.
  Status ReadBlock(const Block& block, std::string& data,
                   std::string_view& entries) const;

  const std::unique_ptr<RandomAccessFile> file_;
  std::string filter_;
  std::vector<Block> blocks_;
};

}  // namespace lsm
