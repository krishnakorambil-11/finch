#include "write_batch.h"

#include "coding.h"

namespace lsm {

std::string EncodeBatch(std::uint64_t first_sequence,
                        const std::vector<Operation>& operations) {
  std::string data;
  PutFixed64(data, first_sequence);
  PutFixed32(data, static_cast<std::uint32_t>(operations.size()));
  for (const Operation& operation : operations) {
    data.push_back(static_cast<char>(operation.type));
    PutString(data, operation.key);
    PutString(data, operation.value);
  }
  return data;
}

bool DecodeBatch(std::string_view data, std::uint64_t& first_sequence,
                 std::vector<Operation>& operations) {
  operations.clear();
  std::uint32_t count = 0;
  if (!GetFixed64(data, first_sequence) || !GetFixed32(data, count)) {
    return false;
  }
  for (std::uint32_t i = 0; i < count; ++i) {
    if (data.empty()) return false;
    const auto type = static_cast<EntryType>(data.front());
    if (type != EntryType::kValue && type != EntryType::kTombstone) {
      return false;
    }
    data.remove_prefix(1);
    std::string_view key;
    std::string_view value;
    if (!GetString(data, key) || !GetString(data, value)) return false;
    operations.push_back({type, std::string(key), std::string(value)});
  }
  return data.empty();
}

}  // namespace lsm
