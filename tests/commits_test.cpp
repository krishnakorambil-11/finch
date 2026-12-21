#include "commits.h"

#include <gtest/gtest.h>

#include <filesystem>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "history.h"

namespace lsm {
namespace {

namespace fs = std::filesystem;

class CommitsTest : public testing::Test {
 protected:
  void SetUp() override {
    folder_ = fs::path(testing::TempDir()) /
              (std::string("lsm_commits_") +
               testing::UnitTest::GetInstance()->current_test_info()->name());
    fs::remove_all(folder_);
    Reopen();
  }
  void TearDown() override {
    commits_.reset();
    engine_.reset();
    std::error_code ignored;
    fs::remove_all(folder_, ignored);
  }

  // Small files, so that a few hundred commits are flushed and merged.
  void Reopen() {
    commits_.reset();
    engine_.reset();
    Options options;
    options.sync_mode = SyncMode::kNever;
    options.skip_list_size = 4096;
    options.level0_tables = 3;
    options.table_size = 4096;
    options.level1_bytes = 16384;
    options.level_size_multiplier = 3;
    const Status status =
        Engine::Open(folder_, HistoryOptions(options), engine_);
    ASSERT_TRUE(status.ok()) << status.message();
    commits_ = std::make_unique<Commits>(*engine_);
  }

  bool Add(const Commit& commit) {
    bool added = false;
    const Status status = commits_->Add(commit, added);
    EXPECT_TRUE(status.ok()) << status.message();
    return added;
  }

  std::string AddError(const Commit& commit) {
    bool added = true;
    const Status status = commits_->Add(commit, added);
    EXPECT_FALSE(added);
    return status.ok() ? "" : status.message();
  }

  // The hashes found, in order.
  std::vector<std::string> Search(std::string_view query,
                                  std::string_view repo = "",
                                  std::size_t limit = 20) {
    std::vector<Commit> found;
    const Status status = commits_->Search(query, repo, limit, found);
    EXPECT_TRUE(status.ok()) << status.message();
    std::vector<std::string> hashes;
    for (const Commit& commit : found) hashes.push_back(commit.hash);
    return hashes;
  }

  std::optional<Commit> Read(std::string_view repo, std::string_view hash) {
    std::optional<Commit> commit;
    const Status status = commits_->Read(repo, hash, commit);
    EXPECT_TRUE(status.ok()) << status.message();
    return commit;
  }

  fs::path folder_;
  std::unique_ptr<Engine> engine_;
  std::unique_ptr<Commits> commits_;
};

using Hashes = std::vector<std::string>;

TEST_F(CommitsTest, SavesAndFindsCommitsNewestFirst) {
  const Commit flush{"finch", "aaaa01", 1'766'000'000,
                     "Flush the skip list to a table", {"src/engine.cpp"}};
  const Commit merge{"finch", "bbbb02", 1'766'200'000,
                     "Merge level 0 tables", {"src/engine.cpp", "src/table.cpp"}};
  // Saved last, but committed in between.
  const Commit bloom{"finch", "cccc03", 1'766'100'000,
                     "Bloom filters for every table", {"src/bloom.cpp"}};
  EXPECT_TRUE(Add(flush));
  EXPECT_TRUE(Add(merge));
  EXPECT_TRUE(Add(bloom));

  EXPECT_EQ(Read("finch", "bbbb02"), merge);
  EXPECT_EQ(Read("finch", "dddd04"), std::nullopt);
  EXPECT_EQ(Read("other", "bbbb02"), std::nullopt);

  EXPECT_EQ(Search("table"), (Hashes{"bbbb02", "cccc03", "aaaa01"}));
  // File names are searched too.
  EXPECT_EQ(Search("engine"), (Hashes{"bbbb02", "aaaa01"}));
  EXPECT_EQ(Search("ENGINE merge"), (Hashes{"bbbb02"}));
  EXPECT_EQ(Search("bloom"), (Hashes{"cccc03"}));
  EXPECT_EQ(Search("table", "", 2), (Hashes{"bbbb02", "cccc03"}));
  EXPECT_EQ(Search("postgres"), Hashes{});

  // Through flushes and a restart.
  Reopen();
  EXPECT_EQ(Read("finch", "bbbb02"), merge);
  EXPECT_EQ(Search("table"), (Hashes{"bbbb02", "cccc03", "aaaa01"}));
}

TEST_F(CommitsTest, AddingAgainReplaces) {
  EXPECT_TRUE(Add({"finch", "aaaa01", 100, "Add a typo fix", {"README.md"}}));
  const Commit replaced{"finch", "aaaa01", 200, "Fix the manifest", {}};
  EXPECT_FALSE(Add(replaced));
  EXPECT_EQ(Read("finch", "aaaa01"), replaced);
  EXPECT_EQ(Search("typo"), Hashes{});
  EXPECT_EQ(Search("readme"), Hashes{});
  EXPECT_EQ(Search("manifest"), Hashes{"aaaa01"});

  // The newer time moved it ahead of a commit it used to be behind.
  EXPECT_TRUE(Add({"finch", "bbbb02", 150, "Rewrite the manifest", {}}));
  EXPECT_EQ(Search("manifest"), (Hashes{"aaaa01", "bbbb02"}));
}

TEST_F(CommitsTest, OrdersByTimeNotByDigits) {
  // As text, "999" comes after "1000".
  Add({"finch", "aaaa01", 1000, "Later change", {}});
  Add({"finch", "bbbb02", 999, "Earlier change", {}});
  Add({"finch", "cccc03", 0, "First change", {}});
  EXPECT_EQ(Search("change"), (Hashes{"aaaa01", "bbbb02", "cccc03"}));
}

TEST_F(CommitsTest, CanLookInOneRepo) {
  Add({"finch", "aaaa01", 100, "Fix a crash on startup", {}});
  Add({"website", "bbbb02", 200, "Fix a crash in the menu", {}});
  Add({"finch-docs", "cccc03", 300, "Explain the crash", {}});
  EXPECT_EQ(Search("crash"), (Hashes{"cccc03", "bbbb02", "aaaa01"}));
  EXPECT_EQ(Search("crash", "finch"), Hashes{"aaaa01"});
  EXPECT_EQ(Search("crash", "website"), Hashes{"bbbb02"});
  EXPECT_EQ(Search("crash", "nothing"), Hashes{});
  // The limit counts only commits from the repo.
  EXPECT_EQ(Search("crash", "finch", 1), Hashes{"aaaa01"});
}

TEST_F(CommitsTest, IsSeparateFromTheDebugHistory) {
  History history(*engine_);
  std::string id;
  ASSERT_TRUE(history.Create({{"error", "crash in the merge"}}, id).ok());
  Add({"finch", "aaaa01", 100, "Fix the merge crash", {}});

  EXPECT_EQ(Search("merge crash"), Hashes{"aaaa01"});
  std::vector<std::string> ids;
  ASSERT_TRUE(history.Search("merge crash", 20, ids).ok());
  EXPECT_EQ(ids, std::vector<std::string>{id});
}

TEST_F(CommitsTest, ManyCommitsSurviveMerging) {
  for (int i = 0; i < 400; ++i) {
    const std::string hash = "abc" + std::to_string(1000 + i);
    Add({"finch", hash, 1000 + i,
         i % 2 ? "odd change to the engine" : "even change to the server",
         {"file" + std::to_string(i % 7)}});
  }
  // Replace some, so merging has old versions to drop.
  for (int i = 0; i < 400; i += 5) {
    Add({"finch", "abc" + std::to_string(1000 + i), 1000 + i,
         "replaced change", {}});
  }
  Reopen();
  ASSERT_GE(engine_->Stats().size(), 2u) << "never merged";

  const Hashes odd = Search("odd", "", 1000);
  const Hashes replaced = Search("replaced", "", 1000);
  EXPECT_EQ(replaced.size(), 80u);
  // 200 odd ones, less the 40 odd ones among those replaced.
  EXPECT_EQ(odd.size(), 160u);
  EXPECT_EQ(odd.front(), "abc1399");
  // 57 commits change file3; replacing 12 of them took their files away.
  EXPECT_EQ(Search("file3", "", 1000).size(), 45u);
}

TEST_F(CommitsTest, RejectsWhatCouldReachIntoOtherKeys) {
  EXPECT_NE(AddError({"", "aaaa01", 0, "rejected", {}}), "");
  EXPECT_NE(AddError({"a/b", "aaaa01", 0, "rejected", {}}), "");
  EXPECT_NE(AddError({"..", "aaaa01", 0, "rejected", {}}), "");
  EXPECT_NE(AddError({"finch", "AAAA01", 0, "rejected", {}}), "");
  EXPECT_NE(AddError({"finch", "abc", 0, "rejected", {}}), "");
  EXPECT_NE(AddError({"finch", "aaaa/01", 0, "rejected", {}}), "");
  EXPECT_NE(AddError({"finch", "aaaa01", -1, "x", {}}), "");
  EXPECT_NE(AddError({"finch", "aaaa01", 0, "rejected", {"a\nb"}}), "");
  EXPECT_NE(AddError({"finch", "aaaa01", 0, "rejected", {""}}), "");
  EXPECT_EQ(Search("rejected"), Hashes{});

  std::optional<Commit> commit;
  EXPECT_FALSE(commits_->Read("a/b", "aaaa01", commit).ok());
  std::vector<Commit> found;
  EXPECT_FALSE(commits_->Search("the", "", 20, found).ok());
  EXPECT_FALSE(commits_->Search("rejected", "a/b", 20, found).ok());
}

}  // namespace
}  // namespace lsm
