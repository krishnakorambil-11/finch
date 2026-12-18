#include "bloom.h"

#include <algorithm>

namespace lsm {
namespace {

// Each key should set about 0.69 bits for every bit of room it has. More
// fills the filter up too fast; fewer checks too little.
std::size_t BitsSetPerKey(std::size_t bits_per_key) {
  return std::clamp<std::size_t>(bits_per_key * 69 / 100, 1, 30);
}

// Instead of a separate hash for each bit, start at one half of the hash and
// step by the other. Works as well as independent hashes for this.
template <typename Visit>
void ForEachBit(std::uint64_t hash, std::size_t bits_set,
                std::size_t total_bits, Visit visit) {
  std::uint32_t bit = static_cast<std::uint32_t>(hash);
  const std::uint32_t step = static_cast<std::uint32_t>(hash >> 32) | 1;
  for (std::size_t i = 0; i < bits_set; ++i) {
    visit(bit % total_bits);
    bit += step;
  }
}

}  // namespace

// FNV-1a, then the splitmix64 finish to spread every input bit over every
// output bit. Checksums like CRC32C are a poor fit: keys that differ only a
// little get hashes that differ in related ways, which fills the same bits.
std::uint64_t BloomHash(std::string_view key) {
  std::uint64_t hash = 14695981039346656037ULL;
  for (const char c : key) {
    hash ^= static_cast<unsigned char>(c);
    hash *= 1099511628211ULL;
  }
  hash ^= hash >> 30;
  hash *= 0xbf58476d1ce4e5b9ULL;
  hash ^= hash >> 27;
  hash *= 0x94d049bb133111ebULL;
  hash ^= hash >> 31;
  return hash;
}

std::string BuildBloomFilter(const std::vector<std::uint64_t>& hashes,
                             std::size_t bits_per_key) {
  const std::size_t bits_set = BitsSetPerKey(bits_per_key);
  // At least 64 bits, so that a filter of a few keys isn't mostly full.
  const std::size_t bytes =
      (std::max<std::size_t>(hashes.size() * bits_per_key, 64) + 7) / 8;
  const std::size_t total_bits = bytes * 8;

  std::string filter(bytes, '\0');
  for (const std::uint64_t hash : hashes) {
    ForEachBit(hash, bits_set, total_bits, [&](std::size_t bit) {
      filter[bit / 8] = static_cast<char>(filter[bit / 8] | (1 << (bit % 8)));
    });
  }
  filter.push_back(static_cast<char>(bits_set));
  return filter;
}

bool BloomMayContain(std::string_view filter, std::string_view key) {
  if (filter.size() < 2) return true;
  const auto bits_set = static_cast<unsigned char>(filter.back());
  const std::size_t total_bits = (filter.size() - 1) * 8;
  bool all_set = true;
  ForEachBit(BloomHash(key), bits_set, total_bits, [&](std::size_t bit) {
    if ((filter[bit / 8] & (1 << (bit % 8))) == 0) all_set = false;
  });
  return all_set;
}

}  // namespace lsm
