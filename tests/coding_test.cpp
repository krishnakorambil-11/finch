#include "coding.h"

#include <gtest/gtest.h>

#include <cstdint>
#include <limits>
#include <string>
#include <string_view>

namespace lsm {
namespace {

TEST(Coding, StoresLowestByteFirst) {
  std::string buffer;
  PutFixed32(buffer, 0x01020304);
  EXPECT_EQ(buffer, std::string("\x04\x03\x02\x01", 4));
}

TEST(Coding, ReadsBackWhatWasWritten) {
  const std::uint32_t max32 = std::numeric_limits<std::uint32_t>::max();
  const std::uint64_t max64 = std::numeric_limits<std::uint64_t>::max();
  std::string buffer;
  PutFixed32(buffer, 0);
  PutFixed32(buffer, 0x80);  // High bit set: catches sign mistakes.
  PutFixed32(buffer, max32);
  PutFixed64(buffer, 0x8000000000000080);
  PutFixed64(buffer, max64);

  std::string_view input = buffer;
  for (std::uint32_t expected : {std::uint32_t{0}, std::uint32_t{0x80}, max32}) {
    std::uint32_t value = 1;
    ASSERT_TRUE(GetFixed32(input, value));
    EXPECT_EQ(value, expected);
  }
  for (std::uint64_t expected : {std::uint64_t{0x8000000000000080}, max64}) {
    std::uint64_t value = 1;
    ASSERT_TRUE(GetFixed64(input, value));
    EXPECT_EQ(value, expected);
  }
  EXPECT_TRUE(input.empty());
}

TEST(Coding, RejectsCutOffInputAndLeavesItAlone) {
  std::string buffer;
  PutFixed64(buffer, 42);
  for (std::size_t length = 0; length < buffer.size(); ++length) {
    std::string_view input(buffer.data(), length);
    std::uint64_t value = 7;
    EXPECT_FALSE(GetFixed64(input, value));
    EXPECT_EQ(value, 7u);
    EXPECT_EQ(input.size(), length);
  }
}

}  // namespace
}  // namespace lsm
