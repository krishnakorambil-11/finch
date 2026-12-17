#include "write_batch.h"

#include <utility>

#include "coding.h"

namespace lsm {
namespace {

void PutString(std::string& dst, std::string_view text) {
  // A length too big for 32 bits can't reach the disk: the WAL rejects any
  // record that large.
  PutFixed32(dst, static_cast<std::uint32_t>(text.size()));
  dst.append(text);
}

bool GetString(std::string_view& input, std::string& text) {
  std::uint32_t size = 0;
  if (!GetFixed32(input, size) || input.size() < size) return false;
  text = input.substr(0, size);
  input.remove_prefix(size);
  return true;
}

}  // namespace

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
    Operation operation{type, "", ""};
    if (!GetString(data, operation.key) || !GetString(data, operation.value)) {
      return false;
    }
    operations.push_back(std::move(operation));
  }
  return data.empty();
}

}  // namespace lsm
