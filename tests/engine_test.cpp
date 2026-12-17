#include "engine.h"

#include <gtest/gtest.h>

#include <atomic>
#include <cstddef>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <string_view>
#include <thread>
#include <vector>

#include "wal_record.h"
#include "write_batch.h"

namespace lsm {
namespace {

namespace fs = std::filesystem;

std::string ReadAll(const fs::path& path) {
  std::ifstream in(path, std::ios::binary);
  return {std::istreambuf_iterator<char>(in), {}};
}

void WriteAll(const fs::path& path, std::string_view contents) {
  std::ofstream(path, std::ios::binary) << contents;
}

std::string Record(std::uint64_t sequence,
                   const std::vector<Operation>& operations) {
  std::string log;
  EXPECT_TRUE(AppendWalRecord(log, EncodeBatch(sequence, operations)));
  return log;
}

class EngineTest : public testing::Test {
 protected:
  void SetUp() override {
    folder_ = fs::path(testing::TempDir()) /
              (std::string("lsm_engine_") +
               testing::UnitTest::GetInstance()->current_test_info()->name());
    fs::remove_all(folder_);
  }
  void TearDown() override {
    engine_.reset();
    std::error_code ignored;
    fs::remove_all(folder_, ignored);
  }

  // Closing does nothing beyond closing the file, so to the files this is the
  // same as a crash between two writes.
  Status Reopen() {
    engine_.reset();
    return Engine::Open(folder_, {}, engine_);
  }

  // Every file except the lock, which is always there.
  std::set<std::string> Files() const {
    std::set<std::string> names;
    for (const auto& file : fs::directory_iterator(folder_)) {
      names.insert(file.path().filename().string());
    }
    names.erase("LOCK");
    return names;
  }

  // Start over with a folder holding only this log.
  void UseLog(std::string_view contents) {
    engine_.reset();
    fs::remove_all(folder_);
    fs::create_directories(folder_);
    WriteAll(folder_ / "000001.wal", contents);
  }

  fs::path folder_;
  std::unique_ptr<Engine> engine_;
};

TEST_F(EngineTest, SavesUpdatesAndDeletes) {
  ASSERT_TRUE(Reopen().ok());
  EXPECT_EQ(engine_->Get("bug"), std::nullopt);
  ASSERT_TRUE(engine_->Put("bug", "open").ok());
  EXPECT_EQ(engine_->Get("bug"), "open");
  ASSERT_TRUE(engine_->Put("bug", "fixed").ok());
  EXPECT_EQ(engine_->Get("bug"), "fixed");
  ASSERT_TRUE(engine_->Delete("bug").ok());
  EXPECT_EQ(engine_->Get("bug"), std::nullopt);
}

TEST_F(EngineTest, EverythingComesBackAcrossManyRestarts) {
  ASSERT_TRUE(Reopen().ok());
  ASSERT_TRUE(engine_->Put("deleted", "x").ok());
  ASSERT_TRUE(engine_->Delete("deleted").ok());
  for (int round = 0; round < 10; ++round) {
    ASSERT_TRUE(engine_->Put("updated", std::to_string(round)).ok());
    ASSERT_TRUE(engine_->Put("key" + std::to_string(round), "kept").ok());
    const Status status = Reopen();
    ASSERT_TRUE(status.ok()) << status.message();
    EXPECT_EQ(engine_->Get("deleted"), std::nullopt);
    EXPECT_EQ(engine_->Get("updated"), std::to_string(round));
    for (int i = 0; i <= round; ++i) {
      EXPECT_EQ(engine_->Get("key" + std::to_string(i)), "kept");
    }
    EXPECT_EQ(Files().size(), 1u);
  }
}

TEST_F(EngineTest, CrashAtAnyPointKeepsWholeBatchesOnly) {
  const std::string first = Record(1, {{EntryType::kValue, "a", "1"},
                                       {EntryType::kValue, "b", "1"}});
  const std::string second = Record(3, {{EntryType::kValue, "a", "2"},
                                        {EntryType::kTombstone, "b", ""},
                                        {EntryType::kValue, "c", "2"}});
  const std::string log = first + second;
  for (std::size_t size = 0; size <= log.size(); ++size) {
    SCOPED_TRACE(size);
    UseLog(std::string_view(log).substr(0, size));
    // Once from the crash, then again after saving something on top of it.
    for (int restart = 0; restart < 2; ++restart) {
      const Status status = Reopen();
      ASSERT_TRUE(status.ok()) << status.message();
      using Value = std::optional<std::string>;
      const bool has_first = size >= first.size();
      const bool has_second = size == log.size();
      EXPECT_EQ(engine_->Get("a"), has_second  ? Value("2")
                                   : has_first ? Value("1")
                                               : std::nullopt);
      EXPECT_EQ(engine_->Get("b"),
                has_first && !has_second ? Value("1") : std::nullopt);
      EXPECT_EQ(engine_->Get("c"), has_second ? Value("2") : std::nullopt);
      if (restart == 0) {
        ASSERT_TRUE(engine_->Put("after", "crash").ok());
      } else {
        EXPECT_EQ(engine_->Get("after"), "crash");
      }
    }
  }
}

TEST_F(EngineTest, DropsAGarbledLastWrite) {
  const std::string first = Record(1, {{EntryType::kValue, "a", "1"}});
  std::string second = Record(2, {{EntryType::kValue, "b", "2"}});
  second.back() ^= 1;
  for (const std::string& tail : {second, std::string(500, '\0')}) {
    UseLog(first + tail);
    const Status status = Reopen();
    ASSERT_TRUE(status.ok()) << status.message();
    EXPECT_EQ(engine_->Get("a"), "1");
    EXPECT_EQ(engine_->Get("b"), std::nullopt);
  }
}

TEST_F(EngineTest, RefusesToOpenWhenSavedDataIsDamaged) {
  const std::string first = Record(1, {{EntryType::kValue, "a", "1"}});
  const std::string second = Record(2, {{EntryType::kValue, "b", "2"}});
  for (std::size_t i = 0; i < first.size(); ++i) {
    SCOPED_TRACE(i);
    std::string log = first + second;
    log[i] ^= 1;
    UseLog(log);
    const Status status = Reopen();
    EXPECT_FALSE(status.ok());
    EXPECT_NE(status.message().find("000001.wal is damaged"),
              std::string::npos);
    EXPECT_EQ(engine_, nullptr);
    EXPECT_EQ(Files(), (std::set<std::string>{"000001.wal"}));
    EXPECT_EQ(ReadAll(folder_ / "000001.wal"), log);
  }
}

TEST_F(EngineTest, RefusesToOpenWhenAWriteIsMissing) {
  UseLog(Record(1, {{EntryType::kValue, "a", "1"}}) +
         Record(3, {{EntryType::kValue, "c", "3"}}));
  const Status status = Reopen();
  EXPECT_FALSE(status.ok());
  EXPECT_NE(status.message().find("expected write 2 but found 3"),
            std::string::npos);
}

TEST_F(EngineTest, RefusesAnUnreadableBatch) {
  const std::string good = EncodeBatch(1, {{EntryType::kValue, "key", "v"}});
  std::string bad_type = good;
  bad_type[12] = 9;
  for (const std::string& payload :
       {good.substr(0, good.size() - 1), good + "x", bad_type}) {
    std::string log;
    ASSERT_TRUE(AppendWalRecord(log, payload));
    UseLog(log);
    EXPECT_FALSE(Reopen().ok());
  }
}

// Opening writes a new log, then deletes the old one. These are the states an
// interrupted opening can leave behind.
TEST_F(EngineTest, SurvivesAnInterruptedOpening) {
  const std::string saved = Record(1, {{EntryType::kValue, "a", "1"}});

  UseLog(saved);
  WriteAll(folder_ / "000002.wal.tmp", saved.substr(0, 5));
  ASSERT_TRUE(Reopen().ok());
  EXPECT_EQ(engine_->Get("a"), "1");
  EXPECT_EQ(Files(), (std::set<std::string>{"000002.wal"}));

  UseLog(saved);
  WriteAll(folder_ / "000002.wal",
           saved + Record(2, {{EntryType::kValue, "a", "2"}}));
  ASSERT_TRUE(Reopen().ok());
  EXPECT_EQ(engine_->Get("a"), "2");
  EXPECT_EQ(Files(), (std::set<std::string>{"000003.wal"}));
}

TEST_F(EngineTest, OnlyOneCanBeOpenAtATime) {
  ASSERT_TRUE(Reopen().ok());
  const std::set<std::string> files = Files();

  std::unique_ptr<Engine> second;
  const Status status = Engine::Open(folder_, {}, second);
  EXPECT_FALSE(status.ok());
  EXPECT_NE(status.message().find("is already open"), std::string::npos);
  EXPECT_EQ(second, nullptr);
  EXPECT_EQ(Files(), files);

  // The first one carries on, and closing it lets another in.
  ASSERT_TRUE(engine_->Put("a", "1").ok());
  engine_.reset();
  ASSERT_TRUE(Engine::Open(folder_, {}, second).ok());
  EXPECT_EQ(second->Get("a"), "1");
}

TEST_F(EngineTest, AFailedOpeningReleasesTheLock) {
  UseLog(Record(5, {{EntryType::kValue, "a", "1"}}));
  ASSERT_FALSE(Reopen().ok());
  // Still the same problem, not "already open".
  EXPECT_NE(Reopen().message().find("is damaged"), std::string::npos);
}

TEST_F(EngineTest, LeavesOtherFilesAlone) {
  UseLog("");
  WriteAll(folder_ / "notes.wal", "mine");
  WriteAll(folder_ / "1x.wal", "mine");
  ASSERT_TRUE(Reopen().ok());
  EXPECT_EQ(Files(),
            (std::set<std::string>{"000002.wal", "1x.wal", "notes.wal"}));
}

TEST_F(EngineTest, AFailedWriteChangesNothing) {
  ASSERT_TRUE(Reopen().ok());
  WriteBatch batch;
  batch.Put("small", "x");
  batch.Put("big", std::string(kMaxWalPayloadSize, 'x'));
  EXPECT_FALSE(engine_->Write(batch).ok());
  EXPECT_EQ(engine_->Get("small"), std::nullopt);
  ASSERT_TRUE(engine_->Put("next", "y").ok());
  ASSERT_TRUE(Reopen().ok());
  EXPECT_EQ(engine_->Get("small"), std::nullopt);
  EXPECT_EQ(engine_->Get("next"), "y");
}

// Two threads save different keys while others read. Run under the thread
// sanitizer in CI.
TEST_F(EngineTest, WorksFromSeveralThreads) {
  ASSERT_TRUE(Engine::Open(folder_, {SyncMode::kNever}, engine_).ok());
  constexpr int kWrites = 2000;
  std::atomic<int> writers_left{2};
  std::atomic<int> failures{0};
  std::vector<std::thread> threads;
  for (const std::string name : {"x", "y"}) {
    threads.emplace_back([&, name] {
      for (int i = 1; i <= kWrites; ++i) {
        if (!engine_->Put(name, std::to_string(i)).ok()) ++failures;
      }
      --writers_left;
    });
    threads.emplace_back([&, name] {
      int last = 0;
      while (writers_left > 0) {
        const int now = std::stoi(engine_->Get(name).value_or("0"));
        if (now < last) ++failures;
        last = now;
      }
    });
  }
  for (std::thread& thread : threads) thread.join();
  EXPECT_EQ(failures, 0);

  ASSERT_TRUE(Reopen().ok());
  EXPECT_EQ(engine_->Get("x"), std::to_string(kWrites));
  EXPECT_EQ(engine_->Get("y"), std::to_string(kWrites));
}

// Every batch sets both keys to the same number, "first" before "second". A
// reader that sees a number in "first" must then find it in "second" too.
TEST_F(EngineTest, ReadersNeverSeePartOfABatch) {
  ASSERT_TRUE(Engine::Open(folder_, {SyncMode::kNever}, engine_).ok());
  std::atomic<bool> done{false};
  std::atomic<int> failures{0};
  std::thread reader([&] {
    while (!done) {
      const int first = std::stoi(engine_->Get("first").value_or("0"));
      const int second = std::stoi(engine_->Get("second").value_or("0"));
      if (second < first) ++failures;
    }
  });
  for (int i = 1; i <= 5000; ++i) {
    WriteBatch batch;
    batch.Put("first", std::to_string(i));
    // Widen the gap between the two, to give the reader a chance to catch it.
    for (int j = 0; j < 20; ++j) batch.Put("filler" + std::to_string(j), "");
    batch.Put("second", std::to_string(i));
    if (!engine_->Write(batch).ok()) ++failures;
  }
  done = true;
  reader.join();
  EXPECT_EQ(failures, 0);
}

}  // namespace
}  // namespace lsm
