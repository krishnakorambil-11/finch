#include "engine.h"

#include <gtest/gtest.h>

#include <algorithm>
#include <atomic>
#include <cstddef>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <map>
#include <memory>
#include <optional>
#include <random>
#include <set>
#include <string>
#include <string_view>
#include <thread>
#include <vector>

#include "files.h"
#include "manifest.h"
#include "table.h"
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

std::optional<std::string> Get(const Engine& engine, std::string_view key) {
  std::optional<std::string> value;
  const Status status = engine.Get(key, value);
  EXPECT_TRUE(status.ok()) << status.message();
  return value;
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
  EXPECT_EQ(Get(*engine_, "bug"), std::nullopt);
  ASSERT_TRUE(engine_->Put("bug", "open").ok());
  EXPECT_EQ(Get(*engine_, "bug"), "open");
  ASSERT_TRUE(engine_->Put("bug", "fixed").ok());
  EXPECT_EQ(Get(*engine_, "bug"), "fixed");
  ASSERT_TRUE(engine_->Delete("bug").ok());
  EXPECT_EQ(Get(*engine_, "bug"), std::nullopt);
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
    EXPECT_EQ(Get(*engine_, "deleted"), std::nullopt);
    EXPECT_EQ(Get(*engine_, "updated"), std::to_string(round));
    for (int i = 0; i <= round; ++i) {
      EXPECT_EQ(Get(*engine_, "key" + std::to_string(i)), "kept");
    }
    // One log and one manifest: opening replaces both and deletes the old.
    EXPECT_EQ(Files().size(), 2u);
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
      EXPECT_EQ(Get(*engine_, "a"), has_second  ? Value("2")
                                   : has_first ? Value("1")
                                               : std::nullopt);
      EXPECT_EQ(Get(*engine_, "b"),
                has_first && !has_second ? Value("1") : std::nullopt);
      EXPECT_EQ(Get(*engine_, "c"), has_second ? Value("2") : std::nullopt);
      if (restart == 0) {
        ASSERT_TRUE(engine_->Put("after", "crash").ok());
      } else {
        EXPECT_EQ(Get(*engine_, "after"), "crash");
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
    EXPECT_EQ(Get(*engine_, "a"), "1");
    EXPECT_EQ(Get(*engine_, "b"), std::nullopt);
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
    EXPECT_EQ(Files(),
              (std::set<std::string>{"000001.manifest", "000001.wal"}));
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
  EXPECT_EQ(Get(*engine_, "a"), "1");
  EXPECT_EQ(Files(),
            (std::set<std::string>{"000001.manifest", "000002.wal"}));

  UseLog(saved);
  WriteAll(folder_ / "000002.wal",
           saved + Record(2, {{EntryType::kValue, "a", "2"}}));
  ASSERT_TRUE(Reopen().ok());
  EXPECT_EQ(Get(*engine_, "a"), "2");
  EXPECT_EQ(Files(),
            (std::set<std::string>{"000001.manifest", "000003.wal"}));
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
  EXPECT_EQ(Get(*second, "a"), "1");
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
            (std::set<std::string>{"000001.manifest", "000002.wal", "1x.wal",
                                   "notes.wal"}));
}

TEST_F(EngineTest, AFailedWriteChangesNothing) {
  ASSERT_TRUE(Reopen().ok());
  WriteBatch batch;
  batch.Put("small", "x");
  batch.Put("big", std::string(kMaxWalPayloadSize, 'x'));
  EXPECT_FALSE(engine_->Write(batch).ok());
  EXPECT_EQ(Get(*engine_, "small"), std::nullopt);
  ASSERT_TRUE(engine_->Put("next", "y").ok());
  ASSERT_TRUE(Reopen().ok());
  EXPECT_EQ(Get(*engine_, "small"), std::nullopt);
  EXPECT_EQ(Get(*engine_, "next"), "y");
}

// Small enough to flush every few writes.
constexpr std::size_t kSmallSkipList = 1024;

std::string Key(int i) {
  std::string key = std::to_string(i);
  return "key" + std::string(4 - key.size(), '0') + key;
}

std::set<std::string> WithExtension(const std::set<std::string>& names,
                                    std::string_view extension) {
  std::set<std::string> found;
  for (const std::string& name : names) {
    if (fs::path(name).extension() == extension) found.insert(name);
  }
  return found;
}

class FlushTest : public EngineTest {
 protected:
  Status Reopen() {
    engine_.reset();
    return Engine::Open(folder_, options_, engine_);
  }

  // Flushing alone: merging would replace the tables these tests look at.
  Options options_{.skip_list_size = kSmallSkipList,
                   .level0_tables = 1000000};

  // Every file but the lock, by name. Read through a stream, which works on
  // files the engine has open.
  std::map<std::string, std::string> Snapshot() const {
    std::map<std::string, std::string> files;
    for (const std::string& name : Files()) {
      files[name] = ReadAll(folder_ / name);
    }
    return files;
  }

  void UseFiles(const std::map<std::string, std::string>& files) {
    engine_.reset();
    fs::remove_all(folder_);
    fs::create_directories(folder_);
    for (const auto& [name, contents] : files) WriteAll(folder_ / name, contents);
  }

  // Keys 0 to count - 1 hold their own number.
  void ExpectKeys(int count) {
    for (int i = 0; i <= count; ++i) {
      using Value = std::optional<std::string>;
      EXPECT_EQ(Get(*engine_, Key(i)),
                i < count ? Value(std::to_string(i)) : std::nullopt)
          << Key(i);
    }
  }
};

TEST_F(FlushTest, FullSkipListIsSavedToATable) {
  ASSERT_TRUE(Reopen().ok());
  for (int i = 0; i < 300; ++i) {
    ASSERT_TRUE(engine_->Put(Key(i), "old").ok());
  }
  // Updates and deletes land in newer tables than the values they replace.
  for (int i = 0; i < 300; i += 2) {
    ASSERT_TRUE(engine_->Put(Key(i), "new").ok());
  }
  for (int i = 0; i < 300; i += 3) {
    ASSERT_TRUE(engine_->Delete(Key(i)).ok());
  }
  auto expect_values = [&] {
    for (int i = 0; i < 300; ++i) {
      using Value = std::optional<std::string>;
      EXPECT_EQ(Get(*engine_, Key(i)), i % 3 == 0   ? std::nullopt
                                       : i % 2 == 0 ? Value("new")
                                                    : Value("old"))
          << Key(i);
    }
  };
  // Possibly while the last flush is still going.
  expect_values();

  engine_.reset();  // Waits for the last flush to finish.
  EXPECT_GT(WithExtension(Files(), ".sst").size(), 10u);
  // Each flush deletes the log it replaced.
  EXPECT_EQ(WithExtension(Files(), ".wal").size(), 1u);
  for (int restart = 0; restart < 2; ++restart) {
    ASSERT_TRUE(Reopen().ok());
    expect_values();
  }
}

TEST_F(FlushTest, ExplainsWhereAReadLooked) {
  using Result = Engine::ReadStep::Result;
  using Source = Engine::ReadStep::Source;
  ASSERT_TRUE(Reopen().ok());
  for (int i = 0; i < 300; ++i) {
    ASSERT_TRUE(engine_->Put(Key(i), "old").ok());
  }
  // Newer tables that span every key, but hold only some of them.
  for (int i = 0; i < 300; i += 10) {
    ASSERT_TRUE(engine_->Put(Key(i), "new").ok());
  }
  ASSERT_TRUE(engine_->Delete(Key(20)).ok());
  // The newest writes are in the skip list again, from the log.
  ASSERT_TRUE(Reopen().ok());
  const std::size_t tables = engine_->Stats().at(0).tables;
  ASSERT_GT(tables, 5u);

  std::map<Result, int> results;
  int found_in_skip_list = 0;
  for (int i = 0; i <= 300; ++i) {
    SCOPED_TRACE(Key(i));
    Engine::ReadExplanation explanation;
    ASSERT_TRUE(engine_->Explain(Key(i), explanation).ok());
    EXPECT_EQ(explanation.sequence, engine_->LastSequence());

    // It reads what Get reads.
    const std::optional<std::string> value = Get(*engine_, Key(i));
    ASSERT_EQ(explanation.found.has_value(), i < 300);
    if (explanation.found) {
      EXPECT_EQ(explanation.found->deleted, !value.has_value());
      if (value) {
        EXPECT_EQ(explanation.found->value, *value);
      }
    }
    EXPECT_EQ(explanation.found && explanation.found->deleted, i == 20);

    // The skip list first, then tables newest first, stopping once found.
    const std::vector<Engine::ReadStep>& steps = explanation.steps;
    ASSERT_FALSE(steps.empty());
    EXPECT_EQ(steps[0].source, Source::kSkipList);
    if (steps[0].result == Result::kFound) {
      ++found_in_skip_list;
      EXPECT_EQ(steps.size(), 1u);
    } else {
      EXPECT_EQ(steps[0].result, Result::kNotHere);
    }
    for (std::size_t s = 1; s < steps.size(); ++s) {
      EXPECT_EQ(steps[s].source, Source::kTable);
      EXPECT_EQ(steps[s].level, 0u);
      if (s > 1) {
        EXPECT_LT(steps[s].table, steps[s - 1].table);
      }
      EXPECT_EQ(steps[s].result == Result::kFound, explanation.found &&
                                                       s + 1 == steps.size());
      ++results[steps[s].result];
    }
    EXPECT_EQ(steps.size() - 1 + explanation.tables_unread, tables);
  }
  // Each way of skipping a table happened, and most keys were in tables.
  EXPECT_GT(results[Result::kOutsideRange], 0);
  EXPECT_GT(results[Result::kFilterSaidNo], 0);
  EXPECT_GT(results[Result::kFound], 200);
  EXPECT_GT(found_in_skip_list, 0);

  // A key still in the skip list is found there, before any table.
  ASSERT_TRUE(engine_->Put(Key(5), "newest").ok());
  Engine::ReadExplanation explanation;
  ASSERT_TRUE(engine_->Explain(Key(5), explanation).ok());
  ASSERT_EQ(explanation.steps.size(), 1u);
  EXPECT_EQ(explanation.steps[0].result, Result::kFound);
  EXPECT_EQ(explanation.found->value, "newest");
  EXPECT_EQ(explanation.found->sequence, engine_->LastSequence());
  EXPECT_EQ(explanation.tables_unread, tables);
}

TEST_F(FlushTest, CountsWhatBloomFiltersDid) {
  using Result = Engine::ReadStep::Result;
  ASSERT_TRUE(Reopen().ok());
  for (int i = 0; i < 300; ++i) {
    ASSERT_TRUE(engine_->Put(Key(i), "old").ok());
  }
  for (int i = 0; i < 300; i += 10) {
    ASSERT_TRUE(engine_->Put(Key(i), "new").ok());
  }
  ASSERT_TRUE(Reopen().ok());
  const auto counts = [&] {
    const Engine::FilterStats stats = engine_->FilterUsage();
    return std::vector<std::uint64_t>{stats.checks, stats.said_no,
                                      stats.false_positives};
  };
  EXPECT_EQ(counts(), (std::vector<std::uint64_t>{0, 0, 0}));

  // What the explanations saw is what was counted.
  std::uint64_t checked = 0, said_no = 0, false_positives = 0;
  for (int i = 0; i <= 300; ++i) {
    Engine::ReadExplanation explanation;
    ASSERT_TRUE(engine_->Explain(Key(i), explanation).ok());
    for (const Engine::ReadStep& step : explanation.steps) {
      if (step.source != Engine::ReadStep::Source::kTable ||
          step.result == Result::kOutsideRange) {
        continue;
      }
      ++checked;
      said_no += step.result == Result::kFilterSaidNo;
      false_positives += step.result == Result::kNotHere;
    }
  }
  EXPECT_GT(said_no, 0u);
  EXPECT_EQ(counts(),
            (std::vector<std::uint64_t>{checked, said_no, false_positives}));

  // Plain reads count the same way.
  for (int i = 0; i <= 300; ++i) Get(*engine_, Key(i));
  EXPECT_EQ(counts(), (std::vector<std::uint64_t>{2 * checked, 2 * said_no,
                                                  2 * false_positives}));
  // Reads of the past don't count at all.
  std::optional<std::string> value;
  ASSERT_TRUE(engine_->Get(Key(1), value, 1).ok());
  EXPECT_EQ(counts()[0], 2 * checked);
}

TEST_F(FlushTest, ReportsTheSkipListSize) {
  ASSERT_TRUE(Reopen().ok());
  Engine::SkipListStats stats = engine_->SkipListUsage();
  EXPECT_EQ(stats.bytes, 0u);
  EXPECT_EQ(stats.limit, kSmallSkipList);
  EXPECT_FALSE(stats.flushing);

  ASSERT_TRUE(engine_->Put("key", "value").ok());
  const std::size_t one = engine_->SkipListUsage().bytes;
  EXPECT_GE(one, 8u);
  ASSERT_TRUE(engine_->Put("key", "value").ok());
  EXPECT_EQ(engine_->SkipListUsage().bytes, 2 * one);

  // Filling it starts a new one.
  std::size_t most = 0;
  for (int i = 0; i < 300; ++i) {
    ASSERT_TRUE(engine_->Put(Key(i), "value").ok());
    most = std::max(most, engine_->SkipListUsage().bytes);
  }
  EXPECT_LT(engine_->SkipListUsage().bytes, most);
  EXPECT_LE(most, kSmallSkipList + 100);
}

// Finds the write that starts a flush, and keeps the files from just before
// it and from once the flush is finished. Mixing the two gives each state a
// crash part way through the flush could leave.
TEST_F(FlushTest, CrashDuringAFlushLosesNothing) {
  ASSERT_TRUE(Reopen().ok());
  std::map<std::string, std::string> before;
  int count = 0;
  // A flush starts by switching writes to a new log.
  auto switched = [&] {
    for (const std::string& name : WithExtension(Files(), ".wal")) {
      if (!before.contains(name)) return true;
    }
    return false;
  };
  do {
    ASSERT_LT(count, 1000) << "never flushed";
    before = Snapshot();
    ASSERT_TRUE(engine_->Put(Key(count), std::to_string(count)).ok());
    ++count;
  } while (!switched());
  engine_.reset();  // Waits for the flush to finish.
  std::map<std::string, std::string> after = Snapshot();

  std::string table;
  std::string new_log;
  std::string old_log;
  for (const auto& [name, contents] : after) {
    if (before.contains(name)) continue;
    (fs::path(name).extension() == ".sst" ? table : new_log) = name;
  }
  for (const auto& [name, contents] : before) {
    if (!after.contains(name)) old_log = name;
  }
  ASSERT_FALSE(table.empty());
  ASSERT_FALSE(new_log.empty());
  ASSERT_FALSE(old_log.empty());

  struct Case {
    const char* name;
    std::map<std::string, std::string> files;
    int count;  // The write that started the flush went to the new log.
    bool listed;  // Whether the manifest lists the table.
  };
  std::vector<Case> cases = {
      {"new log made, nothing written to it", before, count - 1, false},
      {"writes switched to the new log", before, count, false},
      {"table written, not yet listed", before, count, false},
      {"listed, old log not deleted", after, count, true},
      {"finished", after, count, true},
  };
  cases[0].files[new_log] = "";
  cases[1].files[new_log] = after[new_log];
  cases[2].files[new_log] = after[new_log];
  cases[2].files[table] = after[table];
  cases[3].files[old_log] = before[old_log];

  for (const Case& test : cases) {
    SCOPED_TRACE(test.name);
    UseFiles(test.files);
    // Once from the crash, then again after saving something on top of it.
    for (int restart = 0; restart < 2; ++restart) {
      const Status status = Reopen();
      ASSERT_TRUE(status.ok()) << status.message();
      ExpectKeys(test.count + restart);
      if (restart == 0) {
        ASSERT_TRUE(
            engine_->Put(Key(test.count), std::to_string(test.count)).ok());
      }
    }
    // Leftovers are gone: an unlisted table, and all but one log and manifest.
    // The write after the crash may have started a flush of its own.
    EXPECT_EQ(Files().contains(table), test.listed);
    EXPECT_EQ(WithExtension(Files(), ".wal").size(), 1u);
    EXPECT_EQ(WithExtension(Files(), ".manifest").size(), 1u);
  }
}

TEST_F(FlushTest, RefusesTablesWithoutAManifest) {
  ASSERT_TRUE(Reopen().ok());
  for (int i = 0; i < 100; ++i) ASSERT_TRUE(engine_->Put(Key(i), "x").ok());
  engine_.reset();
  for (const std::string& name : WithExtension(Files(), ".manifest")) {
    fs::remove(folder_ / name);
  }
  const std::set<std::string> files = Files();
  const Status status = Reopen();
  EXPECT_FALSE(status.ok());
  EXPECT_NE(status.message().find("no manifest"), std::string::npos)
      << status.message();
  EXPECT_EQ(Files(), files);
}

TEST_F(FlushTest, MissingTableFails) {
  ASSERT_TRUE(Reopen().ok());
  for (int i = 0; i < 100; ++i) ASSERT_TRUE(engine_->Put(Key(i), "x").ok());
  engine_.reset();
  fs::remove(folder_ / *WithExtension(Files(), ".sst").begin());
  EXPECT_FALSE(Reopen().ok());
}

TEST_F(FlushTest, DamagedTableIsAnErrorNotAMissingKey) {
  ASSERT_TRUE(Reopen().ok());
  for (int i = 0; i < 100; ++i) ASSERT_TRUE(engine_->Put(Key(i), "x").ok());
  engine_.reset();
  // The first table starts with the smallest key's entry.
  const fs::path table = folder_ / *WithExtension(Files(), ".sst").begin();
  std::string contents = ReadAll(table);
  contents[20] ^= 1;
  WriteAll(table, contents);

  ASSERT_TRUE(Reopen().ok());
  std::optional<std::string> value;
  EXPECT_FALSE(engine_->Get(Key(0), value).ok());
  EXPECT_EQ(value, std::nullopt);
}

// Level 0 tables overlap, and newer ones win. Purging merges them into one,
// so that still holds.
TEST_F(FlushTest, PurgeKeepsNewerVersionsOnTop) {
  ASSERT_TRUE(Reopen().ok());
  for (int round = 0; round < 10; ++round) {
    ASSERT_TRUE(engine_->Put("a", std::to_string(round)).ok());
    ASSERT_TRUE(engine_->Put("secret/" + std::to_string(round), "x").ok());
    // About 2 KB, so each round fills the skip list at least once.
    for (int i = 0; i < 30; ++i) {
      ASSERT_TRUE(engine_
                      ->Put("f/" + std::to_string(round) + "/" + Key(i),
                            std::string(40, 'v'))
                      .ok());
    }
  }
  ASSERT_TRUE(engine_->Put("secret/new", "only in the skip list").ok());
  ASSERT_GE(engine_->Stats().at(0).tables, 10u);

  std::uint64_t removed = 0;
  ASSERT_TRUE(engine_
                  ->Purge([](std::string_view key) {
                    return key.starts_with("secret/");
                  }, removed)
                  .ok());
  EXPECT_EQ(removed, 11u);
  EXPECT_EQ(engine_->Stats().at(0).tables, 1u);
  EXPECT_EQ(Get(*engine_, "a"), "9");
  EXPECT_EQ(Get(*engine_, "secret/3"), std::nullopt);
  EXPECT_EQ(Get(*engine_, "secret/new"), std::nullopt);

  // Each flushed table's largest key was a secret/ one, and the manifest
  // records it. Read with the engine closed, so no file is mid-change.
  engine_.reset();
  for (const auto& [name, contents] : Snapshot()) {
    EXPECT_EQ(contents.find("secret/"), std::string::npos) << name;
  }
  ASSERT_TRUE(Reopen().ok());
  ASSERT_TRUE(engine_->Put("b", "after").ok());
  ASSERT_TRUE(Reopen().ok());
  EXPECT_EQ(Get(*engine_, "a"), "9");
  EXPECT_EQ(Get(*engine_, "b"), "after");
  EXPECT_EQ(Get(*engine_, "secret/new"), std::nullopt);
}

class MergeTest : public FlushTest {
 protected:
  MergeTest() {
    options_.level0_tables = 4;
    options_.table_size = 4096;
    // These tests are about merging. Syncing every write only slows them.
    options_.sync_mode = SyncMode::kNever;
  }

  std::uint64_t Bytes(std::size_t level) const {
    const std::vector<LevelStats> stats = engine_->Stats();
    return level < stats.size() ? stats[level].bytes : 0;
  }
  std::uint64_t TotalBytes() const {
    std::uint64_t total = 0;
    for (const LevelStats& level : engine_->Stats()) total += level.bytes;
    return total;
  }
};

TEST_F(MergeTest, Level0IsMergedIntoLevel1) {
  ASSERT_TRUE(Reopen().ok());
  using Value = std::optional<std::string>;
  std::map<std::string, Value> expected;
  for (int i = 0; i < 3000; ++i) {
    const std::string key = Key(i % 700);
    if (i % 7 == 0) {
      ASSERT_TRUE(engine_->Delete(key).ok());
      expected[key] = std::nullopt;
    } else {
      ASSERT_TRUE(engine_->Put(key, std::to_string(i)).ok());
      expected[key] = std::to_string(i);
    }
  }
  const auto expect_all = [&] {
    for (const auto& [key, value] : expected) {
      EXPECT_EQ(Get(*engine_, key), value) << key;
    }
  };
  expect_all();
  const std::vector<LevelStats> stats = engine_->Stats();
  ASSERT_GE(stats.size(), 2u);
  // A merge starts at 4, and up to one more flush can finish first.
  EXPECT_LE(stats[0].tables, 5u);
  // Cut at about table_size, so several tables, none sharing a key.
  EXPECT_GT(stats[1].tables, 2u);

  for (int restart = 0; restart < 2; ++restart) {
    ASSERT_TRUE(Reopen().ok());
    expect_all();
  }
}

TEST_F(MergeTest, OldVersionsAreDropped) {
  ASSERT_TRUE(Reopen().ok());
  for (int round = 0; round < 40; ++round) {
    for (int i = 0; i < 50; ++i) {
      ASSERT_TRUE(
          engine_->Put(Key(i), std::to_string(round) + std::string(100, 'v'))
              .ok());
    }
  }
  for (int i = 0; i < 50; ++i) {
    EXPECT_EQ(Get(*engine_, Key(i)), "39" + std::string(100, 'v'));
  }
  // Over 200 KB was written. Level 1 holds one version of each key, about
  // 7 KB, and level 0 at most five small tables.
  EXPECT_LT(TotalBytes(), 50000u);
}

// Level 1 is the deepest level so far, so a merge into it can drop a
// tombstone along with every older version of its key.
TEST_F(MergeTest, TombstonesAreDroppedAtTheBottom) {
  ASSERT_TRUE(Reopen().ok());
  for (int i = 0; i < 1000; ++i) {
    ASSERT_TRUE(engine_->Put(Key(i), std::string(100, 'v')).ok());
  }
  for (int i = 0; i < 1000; ++i) ASSERT_TRUE(engine_->Delete(Key(i)).ok());
  // Enough other writes to push every tombstone through a merge.
  for (int i = 0; i < 400; ++i) {
    ASSERT_TRUE(engine_->Put("z" + Key(i), std::string(100, 'v')).ok());
  }
  for (int i = 0; i < 1000; ++i) {
    EXPECT_EQ(Get(*engine_, Key(i)), std::nullopt) << Key(i);
  }
  // The 1000 deleted values (about 120 KB) are gone, and so are their
  // tombstones. What's left is mostly the 400 others (about 50 KB).
  EXPECT_LT(Bytes(1), 70000u);
  ASSERT_TRUE(Reopen().ok());
  EXPECT_EQ(Get(*engine_, Key(0)), std::nullopt);
}

// A merge reads every entry of its tables. If one can't be read, the merge
// must fail rather than write what it got and delete the damaged table.
TEST_F(MergeTest, ADamagedTableStopsTheMerge) {
  options_.level0_tables = 1000000;
  ASSERT_TRUE(Reopen().ok());
  for (int i = 0; i < 200; ++i) ASSERT_TRUE(engine_->Put(Key(i), "x").ok());
  engine_.reset();
  const std::set<std::string> tables = WithExtension(Files(), ".sst");
  ASSERT_GE(tables.size(), 2u);
  const fs::path damaged = folder_ / *tables.begin();
  std::string contents = ReadAll(damaged);
  contents[20] ^= 1;
  WriteAll(damaged, contents);

  options_.level0_tables = 2;
  ASSERT_TRUE(Reopen().ok());
  // The merge starts with the next flush. Once it fails, writes that need a
  // new skip list fail too, instead of piling up.
  Status status = Status::Ok();
  for (int i = 0; i < 1000 && status.ok(); ++i) {
    status = engine_->Put("new" + Key(i), "y");
  }
  EXPECT_FALSE(status.ok());
  EXPECT_NE(status.message().find("damaged"), std::string::npos)
      << status.message();
  engine_.reset();
  EXPECT_EQ(ReadAll(damaged), contents);
}

class DeepMergeTest : public MergeTest {
 protected:
  DeepMergeTest() {
    options_.table_size = 2048;
    options_.level1_bytes = 8192;
    options_.level_size_multiplier = 4;
  }

  // The manifest's tables, read with the engine closed.
  std::map<std::uint64_t, TableInfo> Tables() {
    engine_.reset();
    std::unique_ptr<Manifest> manifest;
    EXPECT_TRUE(Manifest::Open(folder_, manifest).ok());
    return manifest->state().tables;
  }
};

// Below level 0, tables in a level never share a key, so a read checks at
// most one table per level.
void ExpectLevelsDontOverlap(const std::map<std::uint64_t, TableInfo>& tables) {
  std::map<std::uint32_t, std::vector<TableInfo>> levels;
  for (const auto& [number, table] : tables) {
    levels[table.level].push_back(table);
  }
  for (auto& [level, list] : levels) {
    if (level == 0) continue;
    std::sort(list.begin(), list.end(), [](const auto& a, const auto& b) {
      return a.smallest_key < b.smallest_key;
    });
    for (std::size_t i = 1; i < list.size(); ++i) {
      EXPECT_LT(list[i - 1].largest_key, list[i].smallest_key)
          << "level " << level;
    }
  }
}

TEST_F(DeepMergeTest, LevelsFillAndMergeDown) {
  ASSERT_TRUE(Reopen().ok());
  using Value = std::optional<std::string>;
  std::map<std::string, Value> expected;
  std::mt19937 random(5);
  for (int i = 0; i < 6000; ++i) {
    const std::string key = Key(random() % 3000);
    if (random() % 6 == 0) {
      ASSERT_TRUE(engine_->Delete(key).ok());
      expected[key] = std::nullopt;
    } else {
      const std::string value = std::to_string(i) + std::string(20, 'v');
      ASSERT_TRUE(engine_->Put(key, value).ok());
      expected[key] = value;
    }
  }
  const auto expect_all = [&] {
    for (const auto& [key, value] : expected) {
      ASSERT_EQ(Get(*engine_, key), value) << key;
    }
  };
  expect_all();
  const std::vector<LevelStats> stats = engine_->Stats();
  EXPECT_GE(stats.size(), 3u) << "never reached level 2";
  ExpectLevelsDontOverlap(Tables());
  ASSERT_TRUE(Reopen().ok());
  expect_all();
}

// A tombstone that lands above a level holding an older value of its key
// must stay until it reaches that level.
TEST_F(DeepMergeTest, DeletedKeysStayDeletedAtEveryLevel) {
  ASSERT_TRUE(Reopen().ok());
  for (int round = 0; round < 6; ++round) {
    for (int i = 0; i < 500; ++i) {
      const std::string key = Key(i);
      // Every other round deletes. Older values sink while newer
      // tombstones are still above them.
      ASSERT_TRUE((round % 2 == 0 ? engine_->Put(key, std::string(30, 'v'))
                                  : engine_->Delete(key))
                      .ok());
    }
    for (int i = 0; i < 500; ++i) {
      ASSERT_EQ(Get(*engine_, Key(i)),
                round % 2 == 0 ? std::optional(std::string(30, 'v'))
                               : std::nullopt)
          << "round " << round << " " << Key(i);
    }
  }
  EXPECT_GE(engine_->Stats().size(), 3u) << "never reached level 2";
  ASSERT_TRUE(Reopen().ok());
  for (int i = 0; i < 500; ++i) {
    EXPECT_EQ(Get(*engine_, Key(i)), std::nullopt) << Key(i);
  }
}

class HistoryTest : public DeepMergeTest {
 protected:
  HistoryTest() { options_.keep_history_prefixes = {"debug/", "keep/"}; }

  // How many versions of each key the listed tables hold, read straight from
  // the files with the engine closed.
  std::map<std::string, int> VersionsInTables() {
    std::map<std::string, int> versions;
    for (const auto& [number, info] : Tables()) {
      std::unique_ptr<RandomAccessFile> file;
      EXPECT_FALSE(OpenRandomAccessFile(
          folder_ / (std::string(6 - std::to_string(number).size(), '0') +
                     std::to_string(number) + ".sst"),
          file));
      std::unique_ptr<Table> table;
      EXPECT_TRUE(Table::Open(std::move(file), table).ok());
      const auto it = table->NewIterator();
      for (it->SeekToFirst(); it->Valid(); it->Next()) {
        ++versions[it->entry().key];
      }
      EXPECT_TRUE(it->status().ok());
    }
    return versions;
  }
};

TEST_F(HistoryTest, OnlyChosenPrefixesKeepOldVersions) {
  ASSERT_TRUE(Reopen().ok());
  for (int round = 0; round < 60; ++round) {
    const std::string value = std::to_string(round) + std::string(40, 'v');
    // A delete every tenth round, which history keeps too.
    if (round % 10 == 9) {
      ASSERT_TRUE(engine_->Delete("debug/1").ok());
      ASSERT_TRUE(engine_->Delete("idx/a").ok());
    } else {
      ASSERT_TRUE(engine_->Put("debug/1", value).ok());
      ASSERT_TRUE(engine_->Put("idx/a", value).ok());
    }
    // Filler, to push both keys through merges.
    for (int i = 0; i < 30; ++i) {
      ASSERT_TRUE(engine_->Put("f/" + Key(round * 30 + i), value).ok());
    }
  }
  EXPECT_EQ(Get(*engine_, "debug/1"), std::nullopt);
  EXPECT_GE(engine_->Stats().size(), 3u) << "never reached level 2";

  // Writes still in the logs aren't in tables. Reopening keeps them in the
  // skip list, so push them out with more filler first.
  for (int i = 0; i < 200; ++i) {
    ASSERT_TRUE(engine_->Put("g/" + Key(i), std::string(40, 'v')).ok());
  }
  std::map<std::string, int> versions = VersionsInTables();
  EXPECT_EQ(versions["debug/1"], 60);
  EXPECT_LE(versions["idx/a"], 1);
}

// At the bottom level a tombstone would normally go, along with every older
// version. Under a history prefix the delete is part of the history.
TEST_F(HistoryTest, DeletesAreKeptAtTheBottom) {
  options_.level1_bytes = 1 << 30;  // Level 1 is the bottom.
  ASSERT_TRUE(Reopen().ok());
  ASSERT_TRUE(engine_->Put("debug/1", "open").ok());
  ASSERT_TRUE(engine_->Delete("debug/1").ok());
  ASSERT_TRUE(engine_->Put("idx/a", "x").ok());
  ASSERT_TRUE(engine_->Delete("idx/a").ok());
  for (int i = 0; i < 300; ++i) {
    ASSERT_TRUE(engine_->Put("f/" + Key(i), std::string(40, 'v')).ok());
  }
  EXPECT_EQ(engine_->Stats().size(), 2u);
  std::map<std::string, int> versions = VersionsInTables();
  EXPECT_EQ(versions["debug/1"], 2);
  EXPECT_EQ(versions["idx/a"], 0);
}

// Each write's sequence number names a moment. Reading as of it gives the
// value then, even after the versions have moved down through merges.
TEST_F(HistoryTest, ReadsThePast) {
  ASSERT_TRUE(Reopen().ok());
  struct Written {
    std::uint64_t sequence;
    std::optional<std::string> value;
  };
  std::vector<Written> history;
  for (int round = 0; round < 40; ++round) {
    if (round % 7 == 6) {
      ASSERT_TRUE(engine_->Delete("debug/1").ok());
      history.push_back({engine_->LastSequence(), std::nullopt});
    } else {
      const std::string value = "v" + std::to_string(round);
      ASSERT_TRUE(engine_->Put("debug/1", value).ok());
      history.push_back({engine_->LastSequence(), value});
    }
    for (int i = 0; i < 30; ++i) {
      ASSERT_TRUE(engine_->Put("f/" + Key(round * 30 + i), "x").ok());
    }
  }
  const auto check = [&] {
    std::vector<Engine::Version> versions;
    ASSERT_TRUE(engine_->GetVersions("debug/1", versions).ok());
    ASSERT_EQ(versions.size(), history.size());
    for (std::size_t i = 0; i < history.size(); ++i) {
      const Written& written = history[history.size() - 1 - i];
      EXPECT_EQ(versions[i].sequence, written.sequence);
      EXPECT_EQ(versions[i].deleted, !written.value.has_value());
      EXPECT_EQ(versions[i].value, written.value.value_or(""));
    }
    for (std::size_t i = 0; i < history.size(); ++i) {
      std::optional<std::string> value;
      // At the moment of each write, and just before the next one.
      ASSERT_TRUE(engine_->Get("debug/1", value, history[i].sequence).ok());
      EXPECT_EQ(value, history[i].value);
      ASSERT_TRUE(engine_->Get("debug/1", value, history[i].sequence + 5).ok());
      EXPECT_EQ(value, history[i].value);
    }
    std::optional<std::string> before;
    ASSERT_TRUE(engine_->Get("debug/1", before, history[0].sequence - 1).ok());
    EXPECT_EQ(before, std::nullopt);
  };
  check();
  EXPECT_GE(engine_->Stats().size(), 3u) << "never reached level 2";
  ASSERT_TRUE(Reopen().ok());
  check();

  // Without history, merged keys keep just their newest version.
  std::vector<Engine::Version> versions;
  ASSERT_TRUE(engine_->GetVersions("f/" + Key(0), versions).ok());
  EXPECT_EQ(versions.size(), 1u);
}

// However many versions a key has, they stay in one table, so tables in a
// level still never share a key.
TEST_F(HistoryTest, ManyVersionsOfOneKeyStayTogether) {
  ASSERT_TRUE(Reopen().ok());
  for (int round = 0; round < 400; ++round) {
    // Each round adds about 60 bytes to keep/big, so its versions alone
    // fill several tables' worth of table_size.
    ASSERT_TRUE(engine_->Put("keep/big", std::string(40, 'v')).ok());
    for (int i = 0; i < 5; ++i) {
      ASSERT_TRUE(engine_->Put("f/" + Key(round * 5 + i), "x").ok());
    }
  }
  for (int i = 0; i < 200; ++i) {
    ASSERT_TRUE(engine_->Put("g/" + Key(i), std::string(40, 'v')).ok());
  }
  const std::map<std::uint64_t, TableInfo> tables = Tables();
  ExpectLevelsDontOverlap(tables);
  EXPECT_EQ(VersionsInTables()["keep/big"], 400);
}

// Two threads save different keys while others read. Run under the thread
// sanitizer in CI.
TEST_F(EngineTest, WorksFromSeveralThreads) {
  // Small, so that reads run alongside flushes.
  ASSERT_TRUE(
      Engine::Open(folder_, {SyncMode::kNever, kSmallSkipList}, engine_).ok());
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
        const int now = std::stoi(Get(*engine_, name).value_or("0"));
        if (now < last) ++failures;
        last = now;
      }
    });
  }
  for (std::thread& thread : threads) thread.join();
  EXPECT_EQ(failures, 0);

  ASSERT_TRUE(Reopen().ok());
  EXPECT_EQ(Get(*engine_, "x"), std::to_string(kWrites));
  EXPECT_EQ(Get(*engine_, "y"), std::to_string(kWrites));
}

// Every batch sets both keys to the same number, "first" before "second". A
// reader that sees a number in "first" must then find it in "second" too.
TEST_F(EngineTest, ReadersNeverSeePartOfABatch) {
  // Flushes every few dozen batches. Each batch is larger than kSmallSkipList.
  ASSERT_TRUE(
      Engine::Open(folder_, {SyncMode::kNever, 64 * 1024}, engine_).ok());
  std::atomic<bool> done{false};
  std::atomic<int> failures{0};
  std::thread reader([&] {
    while (!done) {
      const int first = std::stoi(Get(*engine_, "first").value_or("0"));
      const int second = std::stoi(Get(*engine_, "second").value_or("0"));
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
