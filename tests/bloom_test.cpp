#include "bloom.h"

#include <gtest/gtest.h>

#include <string>
#include <vector>

namespace lsm {
namespace {

std::string Filter(int first, int count) {
  std::vector<std::uint64_t> hashes;
  for (int i = first; i < first + count; ++i) {
    hashes.push_back(BloomHash("key" + std::to_string(i)));
  }
  return BuildBloomFilter(hashes);
}

TEST(Bloom, NeverMissesAnAddedKey) {
  for (const int count : {0, 1, 10, 1000, 100000}) {
    SCOPED_TRACE(count);
    const std::string filter = Filter(0, count);
    for (int i = 0; i < count; ++i) {
      ASSERT_TRUE(BloomMayContain(filter, "key" + std::to_string(i))) << i;
    }
  }
}

TEST(Bloom, RarelyClaimsAKeyThatWasNotAdded) {
  for (const int count : {1, 10, 1000, 100000}) {
    SCOPED_TRACE(count);
    const std::string filter = Filter(0, count);
    // About 10 bits per key, plus the byte that says how many bits a key sets.
    EXPECT_LE(filter.size(), static_cast<std::size_t>(count) * 10 / 8 + 10);
    int wrong = 0;
    constexpr int kTries = 10000;
    for (int i = 0; i < kTries; ++i) {
      if (BloomMayContain(filter, "other" + std::to_string(i))) ++wrong;
    }
    // Expected about 1%.
    EXPECT_LT(wrong, kTries * 2 / 100) << wrong;
  }
}

TEST(Bloom, AnEmptyFilterHasNothing) {
  const std::string filter = Filter(0, 0);
  EXPECT_FALSE(BloomMayContain(filter, ""));
  EXPECT_FALSE(BloomMayContain(filter, "key0"));
}

// Damage is caught by the table's checksum. Even so, a filter too short to be
// valid must not hide keys.
TEST(Bloom, AnInvalidFilterHidesNothing) {
  EXPECT_TRUE(BloomMayContain("", "key"));
  EXPECT_TRUE(BloomMayContain("x", "key"));
}

// The bits a key sets must never change, or tables written by one build
// would hide keys from the next.
TEST(Bloom, FormatIsFixed) {
  std::vector<std::uint64_t> hashes = {BloomHash("bug"), BloomHash("fix")};
  const std::string filter = BuildBloomFilter(hashes);
  std::string hex;
  for (const unsigned char c : filter) {
    static constexpr char kDigits[] = "0123456789abcdef";
    hex += kDigits[c >> 4];
    hex += kDigits[c & 15];
  }
  EXPECT_EQ(hex, "026030108904020406");
}

}  // namespace
}  // namespace lsm
