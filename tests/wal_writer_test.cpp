#include "wal_writer.h"

#include <gtest/gtest.h>

#include <filesystem>
#include <fstream>
#include <iterator>
#include <memory>
#include <string>
#include <string_view>
#include <system_error>
#include <vector>

#include "wal_record.h"
#include "writable_file.h"

namespace lsm {
namespace {

const std::error_code kDiskFull =
    std::make_error_code(std::errc::no_space_on_device);
const std::error_code kIoError = std::make_error_code(std::errc::io_error);

// What a fake disk was asked to do, and which failures it should cause.
struct FakeDisk {
  std::string contents;
  std::vector<std::string> calls;
  std::error_code append_error;
  std::error_code sync_error;
};

class FakeFile final : public WritableFile {
 public:
  explicit FakeFile(FakeDisk& disk) : disk_(disk) {}

  std::error_code Append(std::string_view data) override {
    disk_.calls.push_back("append");
    // A failed write leaves half the data behind, as a full disk can.
    if (disk_.append_error) data = data.substr(0, data.size() / 2);
    disk_.contents += data;
    return disk_.append_error;
  }

  std::error_code Sync() override {
    disk_.calls.push_back("sync");
    return disk_.sync_error;
  }

 private:
  FakeDisk& disk_;
};

using Calls = std::vector<std::string>;

std::vector<std::string> ReadPayloads(std::string_view log) {
  std::vector<std::string> payloads;
  std::string_view payload;
  while (ReadWalRecord(log, payload) == WalReadResult::kRecord) {
    payloads.emplace_back(payload);
  }
  return payloads;
}

TEST(WalWriter, SyncsEveryRecordAfterWritingIt) {
  FakeDisk disk;
  WalWriter writer(std::make_unique<FakeFile>(disk), SyncMode::kEveryWrite);
  EXPECT_FALSE(writer.Append("one"));
  EXPECT_EQ(disk.calls, (Calls{"append", "sync"}));
  EXPECT_FALSE(writer.Append("two"));
  EXPECT_EQ(disk.calls, (Calls{"append", "sync", "append", "sync"}));
}

TEST(WalWriter, FasterModeDoesNotSync) {
  FakeDisk disk;
  WalWriter writer(std::make_unique<FakeFile>(disk), SyncMode::kNever);
  EXPECT_FALSE(writer.Append("one"));
  EXPECT_EQ(disk.calls, (Calls{"append"}));
}

TEST(WalWriter, StopsForGoodAfterAFailedWrite) {
  FakeDisk disk;
  WalWriter writer(std::make_unique<FakeFile>(disk), SyncMode::kEveryWrite);
  ASSERT_FALSE(writer.Append("saved"));

  disk.append_error = kDiskFull;
  EXPECT_EQ(writer.Append("lost"), kDiskFull);

  // Space is free again, but a record added now would sit behind half a
  // record, where it could never be read back.
  disk.append_error.clear();
  disk.calls.clear();
  EXPECT_EQ(writer.Append("too late"), kDiskFull);
  EXPECT_TRUE(disk.calls.empty());
  EXPECT_EQ(ReadPayloads(disk.contents), (std::vector<std::string>{"saved"}));
}

TEST(WalWriter, StopsForGoodAfterAFailedSync) {
  FakeDisk disk;
  disk.sync_error = kIoError;
  WalWriter writer(std::make_unique<FakeFile>(disk), SyncMode::kEveryWrite);
  EXPECT_EQ(writer.Append("lost"), kIoError);

  disk.sync_error.clear();
  disk.calls.clear();
  EXPECT_EQ(writer.Append("too late"), kIoError);
  EXPECT_TRUE(disk.calls.empty());
}

TEST(WalWriter, OversizedRecordDoesNotStopTheLog) {
  FakeDisk disk;
  WalWriter writer(std::make_unique<FakeFile>(disk), SyncMode::kEveryWrite);
  EXPECT_TRUE(writer.Append(std::string(kMaxWalPayloadSize + 1, 'x')));
  EXPECT_TRUE(disk.calls.empty());
  EXPECT_FALSE(writer.Append("fine"));
}

// The same steps, using a real file.
class WalFile : public testing::Test {
 protected:
  void SetUp() override {
    folder_ = std::filesystem::path(testing::TempDir()) /
              (std::string("lsm_wal_") +
               testing::UnitTest::GetInstance()->current_test_info()->name());
    std::filesystem::remove_all(folder_);
    std::filesystem::create_directories(folder_);
  }
  void TearDown() override {
    std::error_code ignored;
    std::filesystem::remove_all(folder_, ignored);
  }

  static std::string Contents(const std::filesystem::path& path) {
    std::ifstream in(path, std::ios::binary);
    return {std::istreambuf_iterator<char>(in), {}};
  }

  std::filesystem::path folder_;
};

TEST_F(WalFile, RecordsCanBeReadBackFromDisk) {
  // Line endings and zero bytes must not be changed on the way to disk.
  const std::vector<std::string> payloads = {
      "first", "", std::string("a\nb\r\n\0c", 7), std::string(100000, 'x')};
  const auto path = folder_ / "1.wal";
  std::unique_ptr<WritableFile> file;
  ASSERT_FALSE(CreateWritableFile(path, file));
  WalWriter writer(std::move(file), SyncMode::kEveryWrite);
  for (const std::string& payload : payloads) {
    ASSERT_FALSE(writer.Append(payload));
  }
  // The writer is still open, so this doesn't depend on a clean shutdown.
  EXPECT_EQ(ReadPayloads(Contents(path)), payloads);
}

TEST_F(WalFile, NeverOverwritesAnExistingFile) {
  const auto path = folder_ / "1.wal";
  std::ofstream(path) << "precious";
  std::unique_ptr<WritableFile> file;
  EXPECT_EQ(CreateWritableFile(path, file), std::errc::file_exists);
  EXPECT_EQ(file, nullptr);
  EXPECT_EQ(Contents(path), "precious");
}

TEST_F(WalFile, ReportsAMissingFolder) {
  std::unique_ptr<WritableFile> file;
  EXPECT_TRUE(CreateWritableFile(folder_ / "missing" / "1.wal", file));
  EXPECT_EQ(file, nullptr);
}

}  // namespace
}  // namespace lsm
