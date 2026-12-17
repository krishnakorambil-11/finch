// A group of writes that are saved together or not at all.
#pragma once

#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

#include "skip_list.h"

namespace lsm {

struct Operation {
  EntryType type;
  std::string key;
  std::string value;
};

class WriteBatch {
 public:
  void Put(std::string_view key, std::string_view value) {
    operations_.push_back(
        {EntryType::kValue, std::string(key), std::string(value)});
  }
  void Delete(std::string_view key) {
    operations_.push_back({EntryType::kTombstone, std::string(key), ""});
  }
  const std::vector<Operation>& operations() const { return operations_; }

 private:
  std::vector<Operation> operations_;
};

// A batch as stored in one WAL record:
//
//   first sequence number (8 bytes) | number of operations (4) | operations
//
// and each operation as:
//
//   type (1 byte) | key length (4) | key | value length (4) | value
//
// Operations take consecutive sequence numbers, starting from the first.
std::string EncodeBatch(std::uint64_t first_sequence,
                        const std::vector<Operation>& operations);

// Returns false if `data` is not exactly one encoded batch.
[[nodiscard]] bool DecodeBatch(std::string_view data,
                               std::uint64_t& first_sequence,
                               std::vector<Operation>& operations);

}  // namespace lsm
