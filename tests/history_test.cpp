#include "history.h"

#include <gtest/gtest.h>

#include "files.h"

#include <filesystem>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace lsm {
namespace {

namespace fs = std::filesystem;

using Ids = std::vector<std::string>;

class HistoryLayerTest : public testing::Test {
 protected:
  void SetUp() override {
    folder_ = fs::path(testing::TempDir()) /
              (std::string("lsm_history_") +
               testing::UnitTest::GetInstance()->current_test_info()->name());
    fs::remove_all(folder_);
    Reopen();
  }
  void TearDown() override {
    history_.reset();
    engine_.reset();
    std::error_code ignored;
    fs::remove_all(folder_, ignored);
  }

  void Reopen() {
    history_.reset();
    engine_.reset();
    Options options;
    options.sync_mode = SyncMode::kNever;
    options.skip_list_size = small_ ? 2048 : options.skip_list_size;
    options.level0_tables = 3;
    options.table_size = 2048;
    options.level1_bytes = 8192;
    options.level_size_multiplier = 3;
    const Status status =
        Engine::Open(folder_, HistoryOptions(options), engine_);
    ASSERT_TRUE(status.ok()) << status.message();
    history_ = std::make_unique<History>(*engine_);
  }

  std::string Create(const Fields& fields) {
    std::string id;
    const Status status = history_->Create(fields, id);
    EXPECT_TRUE(status.ok()) << status.message();
    return id;
  }

  Ids Search(std::string_view query, std::size_t limit = 20) {
    Ids ids;
    const Status status = history_->Search(query, limit, ids);
    EXPECT_TRUE(status.ok()) << status.message();
    return ids;
  }

  std::optional<Fields> Read(std::string_view id) {
    std::optional<Fields> fields;
    const Status status = history_->Read(id, fields);
    EXPECT_TRUE(status.ok()) << status.message();
    return fields;
  }

  // Every file's bytes, read with the engine closed so that nothing changes
  // underneath. Closing waits for a flush or merge that is under way.
  std::string AllFiles() {
    history_.reset();
    engine_.reset();
    std::string all;
    for (const fs::directory_entry& file : fs::directory_iterator(folder_)) {
      std::string contents;
      EXPECT_FALSE(ReadFile(file.path(), contents)) << file.path();
      all += contents;
    }
    Reopen();
    return all;
  }

  fs::path folder_;
  bool small_ = false;
  std::unique_ptr<Engine> engine_;
  std::unique_ptr<History> history_;
};

TEST(Words, SplitsLowercasesAndSkipsCommonWords) {
  EXPECT_EQ(Words("Segfault in parse_header() when the input IS empty!"),
            (std::vector<std::string>{"segfault", "parse", "header", "input",
                                      "empty"}));
  // Single letters, repeats, and words over 40 characters are left out.
  EXPECT_EQ(Words("a b cc cc " + std::string(41, 'x') + " dd"),
            (std::vector<std::string>{"cc", "dd"}));
  EXPECT_TRUE(Words("").empty());
  EXPECT_TRUE(Words("--- !!! the of").empty());
}

TEST_F(HistoryLayerTest, CreatesReadsAndUpdates) {
  const std::string id =
      Create({{"error", "Segfault in parse_header"}, {"status", "open"}});
  EXPECT_EQ(id, "00000001");
  EXPECT_EQ(Create({{"error", "other"}}), "00000002");
  EXPECT_EQ(Read(id), (Fields{{"error", "Segfault in parse_header"},
                              {"status", "open"}}));
  const Fields fixed = {{"error", "Segfault in parse_header"},
                        {"status", "fixed"},
                        {"fix", "check for empty input"}};
  ASSERT_TRUE(history_->Update(id, fixed).ok());
  EXPECT_EQ(Read(id), fixed);
  EXPECT_EQ(Read("00000099"), std::nullopt);
  EXPECT_FALSE(history_->Update("00000099", fixed).ok());
}

TEST_F(HistoryLayerTest, RejectsIdsThatArentNumbers) {
  std::optional<Fields> fields;
  for (const std::string id : {"", "1/x", "../1", "abc"}) {
    EXPECT_FALSE(history_->Read(id, fields).ok()) << id;
    EXPECT_FALSE(history_->Update(id, {}).ok()) << id;
  }
}

TEST_F(HistoryLayerTest, SearchFindsRecordsWithEveryWord) {
  const std::string a = Create({{"error", "timeout connecting to postgres"}});
  const std::string b = Create({{"error", "postgres password rejected"}});
  const std::string c = Create({{"cause", "TIMEOUT too short"}});
  EXPECT_EQ(Search("postgres"), (Ids{b, a}));  // Newest first.
  EXPECT_EQ(Search("timeout"), (Ids{c, a}));
  EXPECT_EQ(Search("Postgres TIMEOUT"), (Ids{a}));
  EXPECT_EQ(Search("postgres missing"), Ids{});
  EXPECT_EQ(Search("postgres", 1), (Ids{b}));
  Ids ids;
  EXPECT_FALSE(history_->Search("the of", 20, ids).ok());
}

TEST_F(HistoryLayerTest, UpdatesMoveTheIndex) {
  const std::string id = Create({{"error", "flaky test"}});
  ASSERT_TRUE(history_->Update(id, {{"error", "race in cache"}}).ok());
  EXPECT_EQ(Search("flaky"), Ids{});
  EXPECT_EQ(Search("race cache"), Ids{id});
}

TEST_F(HistoryLayerTest, DeleteHidesAndRestoreBringsBack) {
  const std::string id = Create({{"error", "disk full"}});
  const std::uint64_t created = engine_->LastSequence();
  ASSERT_TRUE(history_->Update(id, {{"error", "disk quota"}}).ok());
  ASSERT_TRUE(history_->Delete(id).ok());
  EXPECT_EQ(Read(id), std::nullopt);
  EXPECT_EQ(Search("disk"), Ids{});
  EXPECT_FALSE(history_->Delete(id).ok());

  std::vector<History::Version> versions;
  ASSERT_TRUE(history_->Versions(id, versions).ok());
  ASSERT_EQ(versions.size(), 3u);
  EXPECT_TRUE(versions[0].deleted);
  EXPECT_EQ(versions[1].fields.at("error"), "disk quota");
  EXPECT_EQ(versions[2].fields.at("error"), "disk full");
  EXPECT_EQ(versions[2].sequence, created);

  // Back to the first version, indexed again.
  ASSERT_TRUE(history_->Restore(id, created).ok());
  EXPECT_EQ(Read(id), (Fields{{"error", "disk full"}}));
  EXPECT_EQ(Search("full"), Ids{id});
  EXPECT_EQ(Search("quota"), Ids{});
  // Before it existed, or while deleted, there's nothing to restore.
  EXPECT_FALSE(history_->Restore(id, created - 1).ok());
  EXPECT_FALSE(history_->Restore(id, versions[0].sequence).ok());
}

TEST_F(HistoryLayerTest, IndexesAtMostTheWordCap) {
  std::string text;
  for (std::size_t i = 0; i < History::kMaxWords + 10; ++i) {
    text += "w" + std::to_string(i) + " ";
  }
  const std::string id = Create({{"error", text}});
  EXPECT_EQ(Search("w0"), Ids{id});
  EXPECT_EQ(Search("w" + std::to_string(History::kMaxWords - 1)), Ids{id});
  EXPECT_EQ(Search("w" + std::to_string(History::kMaxWords)), Ids{});
  // Updating drops exactly the words it indexed.
  ASSERT_TRUE(history_->Update(id, {{"error", "short"}}).ok());
  int index_keys = 0;
  ASSERT_TRUE(engine_
                  ->Scan("idx/", [&](std::string_view, std::string_view) {
                    ++index_keys;
                    return true;
                  })
                  .ok());
  EXPECT_EQ(index_keys, 1);
}

TEST_F(HistoryLayerTest, ADamagedIdCounterIsAnError) {
  ASSERT_TRUE(engine_->Put("meta/next_debug_id", "12x").ok());
  std::string id;
  EXPECT_FALSE(history_->Create({{"error", "x"}}, id).ok());
}

// The stage 5 check: once purged, a record's text is in none of the files.
TEST_F(HistoryLayerTest, PurgeLeavesNoTraceInAnyFile) {
  small_ = true;
  Reopen();
  // Its first version gets merged deep down, and its newest stays in the
  // skip list and log. Each holds words only it has.
  const std::string id =
      Create({{"error", "leaked Hunter2Token in logs"}, {"repo", "api"}});
  Ids others;
  for (int i = 0; i < 200; ++i) {
    others.push_back(Create({{"error", "bug" + std::to_string(i) + " common"}}));
  }
  ASSERT_TRUE(history_
                  ->Update(id, {{"error", "rotated Hunter2Token"},
                                {"fix", "Zebracorn99 vault"}})
                  .ok());
  const std::string before = AllFiles();
  for (const std::string_view text :
       {"Hunter2Token", "hunter2token", "zebracorn99", "leaked"}) {
    ASSERT_NE(before.find(text), std::string::npos)
        << text << " was never saved";
  }
  EXPECT_GE(engine_->Stats().size(), 2u) << "never reached level 1";

  ASSERT_TRUE(history_->Purge(id).ok());
  const auto check = [&] {
    const std::string files = AllFiles();
    for (const std::string_view text :
         {"Hunter2Token", "hunter2token", "Zebracorn99", "zebracorn99",
          "leaked", "rotated"}) {
      EXPECT_EQ(files.find(text), std::string::npos) << text;
    }
    EXPECT_EQ(Read(id), std::nullopt);
    std::vector<History::Version> versions;
    ASSERT_TRUE(history_->Versions(id, versions).ok());
    EXPECT_TRUE(versions.empty());
    EXPECT_EQ(Search("hunter2token"), Ids{});
    // Everything else is untouched.
    EXPECT_EQ(Search("common", 1000).size(), 200u);
    EXPECT_EQ(Search("bug57"), Ids{others[57]});
  };
  check();
  // Writing goes on as before, and it all survives a restart.
  const std::string later = Create({{"error", "after purge"}});
  Reopen();
  check();
  EXPECT_EQ(Read(later), (Fields{{"error", "after purge"}}));
  EXPECT_FALSE(history_->Purge(id).ok()) << "nothing left to purge";
}

TEST_F(HistoryLayerTest, PurgeOnlyTakesItsOwnRecord) {
  const std::string one = Create({{"error", "shared word"}});
  const std::string two = Create({{"error", "shared word"}});
  ASSERT_TRUE(history_->Purge(one).ok());
  EXPECT_EQ(Search("shared"), Ids{two});
  EXPECT_FALSE(history_->Purge("00000099").ok());
  EXPECT_FALSE(history_->Purge("../1").ok());
}

// Through flushes, merges into deeper levels, and restarts, every record and
// every version stays findable, and searches only find current words.
TEST_F(HistoryLayerTest, SurvivesMergesAndRestarts) {
  small_ = true;
  Reopen();
  Ids ids;
  for (int i = 0; i < 300; ++i) {
    ids.push_back(Create({{"error", "bug" + std::to_string(i) + " common"},
                          {"status", "open"}}));
    if (i % 3 == 0) {
      ASSERT_TRUE(history_
                      ->Update(ids.back(),
                               {{"error", "bug" + std::to_string(i) + " common"},
                                {"status", "fixed"}})
                      .ok());
    }
  }
  const auto check = [&] {
    EXPECT_EQ(Search("common", 1000).size(), 300u);
    EXPECT_EQ(Search("fixed", 1000).size(), 100u);
    EXPECT_EQ(Search("open", 1000).size(), 200u);
    for (int i = 0; i < 300; i += 37) {
      EXPECT_EQ(Search("bug" + std::to_string(i)), Ids{ids[i]});
      std::vector<History::Version> versions;
      ASSERT_TRUE(history_->Versions(ids[i], versions).ok());
      EXPECT_EQ(versions.size(), i % 3 == 0 ? 2u : 1u);
    }
  };
  check();
  EXPECT_GE(engine_->Stats().size(), 3u) << "never reached level 2";
  Reopen();
  check();
}

}  // namespace
}  // namespace lsm
