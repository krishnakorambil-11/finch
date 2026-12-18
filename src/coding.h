// Numbers and strings as bytes, for everything the engine writes to disk.
//
// Numbers have a fixed size, and their bytes are always stored lowest first (little-endian), so a file written on
// one machine can be read on any other.
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>

namespace lsm {

namespace detail {

template <typename T>
void PutFixed(std::string& dst, T value) {
  for (std::size_t i = 0; i < sizeof(T); ++i) {
    dst.push_back(static_cast<char>((value >> (8 * i)) & 0xff));
  }
}

template <typename T>
bool GetFixed(std::string_view& input, T& value) {
  if (input.size() < sizeof(T)) return false;
  T result = 0;
  for (std::size_t i = 0; i < sizeof(T); ++i) {
    // Go through unsigned char: a plain char can be negative, which would
    // fill the upper bits with ones.
    result |= static_cast<T>(static_cast<unsigned char>(input[i])) << (8 * i);
  }
  value = result;
  input.remove_prefix(sizeof(T));
  return true;
}

}  // namespace detail

// Append `value` to the end of `dst`.
inline void PutFixed32(std::string& dst, std::uint32_t value) {
  detail::PutFixed(dst, value);
}
inline void PutFixed64(std::string& dst, std::uint64_t value) {
  detail::PutFixed(dst, value);
}

// Read a value from the front of `input` and move `input` past it.
// If there are too few bytes, return false and change nothing.
[[nodiscard]] inline bool GetFixed32(std::string_view& input,
                                     std::uint32_t& value) {
  return detail::GetFixed(input, value);
}
[[nodiscard]] inline bool GetFixed64(std::string_view& input,
                                     std::uint64_t& value) {
  return detail::GetFixed(input, value);
}

// The same for a string, stored as its length (4 bytes) and then its bytes.
// A length too big for 32 bits can't reach the disk: the WAL comes first, and
// rejects any record that large. The string read points into `input`'s bytes.
inline void PutString(std::string& dst, std::string_view text) {
  PutFixed32(dst, static_cast<std::uint32_t>(text.size()));
  dst.append(text);
}
[[nodiscard]] inline bool GetString(std::string_view& input,
                                    std::string_view& text) {
  std::string_view rest = input;
  std::uint32_t size = 0;
  if (!GetFixed32(rest, size) || rest.size() < size) return false;
  text = rest.substr(0, size);
  input = rest.substr(size);
  return true;
}

}  // namespace lsm
