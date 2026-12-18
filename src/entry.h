// One version of one key, and the order that versions are sorted in
// everywhere: by key, then from newest to oldest.
#pragma once

#include <cstdint>
#include <string>
#include <string_view>

namespace lsm {

enum class EntryType : std::uint8_t {
  kValue,
  kTombstone,  // Marks the key as deleted.
};

struct Entry {
  std::string key;
  std::uint64_t sequence;
  EntryType type;
  std::string value;
};

// Whether the first position comes before the second.
inline bool IsBefore(std::string_view key_a, std::uint64_t sequence_a,
                     std::string_view key_b, std::uint64_t sequence_b) {
  const int order = key_a.compare(key_b);
  return order < 0 || (order == 0 && sequence_a > sequence_b);
}

}  // namespace lsm
