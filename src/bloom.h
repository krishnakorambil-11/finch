// Bloom filters: a compact summary of a set of keys that answers "definitely
// not here" or "maybe here". Each table keeps one in memory, so a lookup can
// skip a table that doesn't have the key without reading from disk.
//
// Each key sets a few bits, chosen by hashing it. A key whose bits aren't all
// set was never added. A key whose bits are all set probably was, but its bits
// may have been set by other keys instead: with 10 bits per key that happens
// about 1% of the time.
//
//   bits | number of bits set per key (1 byte)
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

namespace lsm {

// What to add for a key. Hashing on the way in means the builder doesn't have
// to keep every key.
std::uint64_t BloomHash(std::string_view key);

// A filter holding the keys these hashes came from.
std::string BuildBloomFilter(const std::vector<std::uint64_t>& hashes,
                             std::size_t bits_per_key = 10);

// False only if `key` was definitely not added. A filter that is too short
// to be valid answers true, so a damaged filter can never hide a key.
bool BloomMayContain(std::string_view filter, std::string_view key);

}  // namespace lsm
