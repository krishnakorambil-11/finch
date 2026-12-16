#include "wal_record.h"

#include <gtest/gtest.h>

#include <cstddef>
#include <string>
#include <string_view>
#include <vector>

namespace lsm {
namespace {

struct ReadAllResult {
  std::vector<std::string> payloads;
  WalReadResult stopped_by;
};

ReadAllResult ReadAll(std::string_view log) {
  ReadAllResult result{{}, WalReadResult::kEnd};
  std::string_view payload;
  while ((result.stopped_by = ReadWalRecord(log, payload)) ==
         WalReadResult::kRecord) {
    result.payloads.emplace_back(payload);
  }
  return result;
}

// Includes an empty payload and one with zero and high-bit bytes.
const std::vector<std::string> kPayloads = {
    "first", "", std::string("\x00\xff\x80\n", 4), "last record"};

std::string BuildLog() {
  std::string log;
  for (const std::string& payload : kPayloads) {
    EXPECT_TRUE(AppendWalRecord(log, payload));
  }
  return log;
}

TEST(WalRecord, ReadsBackEveryRecord) {
  const ReadAllResult result = ReadAll(BuildLog());
  EXPECT_EQ(result.payloads, kPayloads);
  EXPECT_EQ(result.stopped_by, WalReadResult::kEnd);
}

TEST(WalRecord, CutOffAnywhereKeepsEveryCompleteRecord) {
  const std::string log = BuildLog();
  for (std::size_t size = 0; size <= log.size(); ++size) {
    SCOPED_TRACE(size);
    std::vector<std::string> complete;
    std::size_t end = 0;
    for (const std::string& payload : kPayloads) {
      if (end + kWalHeaderSize + payload.size() > size) break;
      end += kWalHeaderSize + payload.size();
      complete.push_back(payload);
    }

    const ReadAllResult result = ReadAll(std::string_view(log).substr(0, size));
    EXPECT_EQ(result.payloads, complete);
    EXPECT_EQ(result.stopped_by,
              end == size ? WalReadResult::kEnd : WalReadResult::kCutOff);
  }
}

TEST(WalRecord, AnyFlippedBitIsReportedAsDamage) {
  const std::string log = BuildLog();
  for (std::size_t bit = 0; bit < log.size() * 8; ++bit) {
    SCOPED_TRACE(bit);
    std::string damaged = log;
    damaged[bit / 8] = static_cast<char>(damaged[bit / 8] ^ (1 << (bit % 8)));

    // Records before the damaged one are still returned.
    std::size_t intact = 0;
    std::size_t end = 0;
    while (end + kWalHeaderSize + kPayloads[intact].size() <= bit / 8) {
      end += kWalHeaderSize + kPayloads[intact].size();
      ++intact;
    }

    const ReadAllResult result = ReadAll(damaged);
    EXPECT_EQ(result.payloads.size(), intact);
    EXPECT_EQ(result.stopped_by, WalReadResult::kDamaged);
  }
}

// A power cut can leave zeros where data should have been.
TEST(WalRecord, ZerosAreNotARecord) {
  const ReadAllResult result = ReadAll(std::string(64, '\0'));
  EXPECT_TRUE(result.payloads.empty());
  EXPECT_EQ(result.stopped_by, WalReadResult::kDamaged);
}

TEST(WalRecord, FailedReadChangesNothing) {
  std::string log;
  ASSERT_TRUE(AppendWalRecord(log, "hello"));
  log.back() = 'x';
  std::string_view input = log;
  std::string_view payload = "untouched";
  EXPECT_EQ(ReadWalRecord(input, payload), WalReadResult::kDamaged);
  EXPECT_EQ(input, log);
  EXPECT_EQ(payload, "untouched");
}

TEST(WalRecord, RejectsOversizedPayload) {
  std::string log = "existing";
  EXPECT_FALSE(AppendWalRecord(log, std::string(kMaxWalPayloadSize + 1, 'x')));
  EXPECT_EQ(log, "existing");
}

}  // namespace
}  // namespace lsm
