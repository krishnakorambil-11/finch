// Random operations checked against plain std containers, however the data
// is spread between skip lists, levels, and restarts.
#include <gtest/gtest.h>

#include <algorithm>
#include <cstdint>
#include <filesystem>
#include <map>
#include <memory>
#include <optional>
#include <random>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include "engine.h"
#include "write_batch.h"

namespace lsm {
namespace {

namespace fs = std::filesystem;

class ModelTest : public testing::TestWithParam<std::uint32_t> {
 protected:
  void SetUp() override {
    // Each test its own folder: tests may run at the same time.
    const testing::TestInfo* const test =
        testing::UnitTest::GetInstance()->current_test_info();
    std::string name = std::string("lsm_model_") + test->name();
    std::replace(name.begin(), name.end(), '/', '_');
    folder_ = fs::path(testing::TempDir()) / name;
    fs::remove_all(folder_);
  }
  void TearDown() override {
    engine_.reset();
    std::error_code ignored;
    fs::remove_all(folder_, ignored);
  }

  void Reopen() {
    engine_.reset();
    // Tiny limits, so a few thousand writes fill several levels.
    Options options;
    options.sync_mode = SyncMode::kNever;
    options.skip_list_size = 2048;
    options.level0_tables = 3;
    options.table_size = 1024;
    options.level1_bytes = 4096;
    options.level_size_multiplier = 3;
    if (keep_history_) options.keep_history_prefixes = {"h/"};
    const Status status = Engine::Open(folder_, options, engine_);
    ASSERT_TRUE(status.ok()) << status.message();
  }

  // Scan must give exactly the model's keys with this prefix, in order.
  void ExpectSameScan(const std::map<std::string, std::string>& model,
                      const std::string& prefix) {
    std::vector<std::pair<std::string, std::string>> scanned;
    const Status status =
        engine_->Scan(prefix, [&](std::string_view key, std::string_view value) {
          scanned.emplace_back(key, value);
          return true;
        });
    ASSERT_TRUE(status.ok()) << status.message();
    std::vector<std::pair<std::string, std::string>> expected;
    for (auto it = model.lower_bound(prefix);
         it != model.end() && it->first.starts_with(prefix); ++it) {
      expected.emplace_back(*it);
    }
    ASSERT_EQ(scanned, expected) << "prefix " << prefix;
  }

  void ExpectSame(const std::map<std::string, std::string>& model,
                  int key_count) {
    for (const std::string prefix : {"", "k", "k1", "k12", "k399", "k4", "z"}) {
      ASSERT_NO_FATAL_FAILURE(ExpectSameScan(model, prefix));
    }
    for (int i = 0; i < key_count; ++i) {
      const std::string key = "k" + std::to_string(i);
      std::optional<std::string> value;
      const Status status = engine_->Get(key, value);
      ASSERT_TRUE(status.ok()) << status.message();
      const auto it = model.find(key);
      ASSERT_EQ(value, it == model.end() ? std::nullopt
                                         : std::optional(it->second))
          << key;
    }
  }

  fs::path folder_;
  std::unique_ptr<Engine> engine_;
  bool keep_history_ = false;
};

TEST_P(ModelTest, MatchesAMap) {
  std::mt19937 random(GetParam());
  constexpr int kKeys = 400;
  std::map<std::string, std::string> model;
  ASSERT_NO_FATAL_FAILURE(Reopen());
  for (int step = 0; step < 4000; ++step) {
    const int roll = random() % 100;
    // Batches of puts and deletes, mostly small. Some values are long, so
    // tables vary in size.
    WriteBatch batch;
    std::map<std::string, std::optional<std::string>> changes;
    const int size = roll < 90 ? 1 : 1 + random() % 10;
    for (int i = 0; i < size; ++i) {
      const std::string key = "k" + std::to_string(random() % kKeys);
      if (random() % 3 == 0) {
        batch.Delete(key);
        changes[key] = std::nullopt;
      } else {
        const std::string value = std::to_string(step) +
                                  std::string(random() % 8 == 0 ? 200 : 5, 'v');
        batch.Put(key, value);
        changes[key] = value;
      }
    }
    const Status status = engine_->Write(batch);
    ASSERT_TRUE(status.ok()) << status.message();
    for (const auto& [key, value] : changes) {
      if (value) {
        model[key] = *value;
      } else {
        model.erase(key);
      }
    }

    if (step % 500 == 499) {
      ASSERT_NO_FATAL_FAILURE(ExpectSame(model, kKeys));
    }
    // Restarts land at random moments, often with flushes or merges due.
    if (random() % 400 == 0) {
      ASSERT_NO_FATAL_FAILURE(Reopen());
      ASSERT_NO_FATAL_FAILURE(ExpectSame(model, kKeys));
    }
  }
  ASSERT_NO_FATAL_FAILURE(ExpectSame(model, kKeys));
  // Several levels were in use, or this didn't test much.
  EXPECT_GE(engine_->Stats().size(), 3u);
  ASSERT_NO_FATAL_FAILURE(Reopen());
  ASSERT_NO_FATAL_FAILURE(ExpectSame(model, kKeys));
}

// The stage 4 check: keys under a history prefix keep every version through
// merges and restarts, and reading as of any sequence number matches what
// was written then.
TEST_P(ModelTest, KeepsTheWholeHistory) {
  std::mt19937 random(GetParam());
  keep_history_ = true;
  ASSERT_NO_FATAL_FAILURE(Reopen());
  constexpr int kKeys = 100;
  struct Written {
    std::uint64_t sequence;
    std::optional<std::string> value;
  };
  // Every write to every history key, oldest first.
  std::map<std::string, std::vector<Written>> history;
  const auto check = [&] {
    for (const auto& [key, written] : history) {
      std::vector<Engine::Version> versions;
      ASSERT_TRUE(engine_->GetVersions(key, versions).ok());
      ASSERT_EQ(versions.size(), written.size()) << key;
      for (std::size_t i = 0; i < written.size(); ++i) {
        const Written& expected = written[written.size() - 1 - i];
        ASSERT_EQ(versions[i].sequence, expected.sequence) << key;
        ASSERT_EQ(versions[i].deleted, !expected.value) << key;
        ASSERT_EQ(versions[i].value, expected.value.value_or("")) << key;
      }
      // A random moment in this key's life.
      const Written& then = written[random() % written.size()];
      std::optional<std::string> value;
      ASSERT_TRUE(engine_->Get(key, value, then.sequence).ok());
      ASSERT_EQ(value, then.value) << key << " at " << then.sequence;
    }
  };
  for (int step = 0; step < 3000; ++step) {
    // Half the writes go to history keys, half to filler that keeps
    // merges busy.
    if (random() % 2 == 0) {
      const std::string key = "h/" + std::to_string(random() % kKeys);
      std::optional<std::string> value;
      if (random() % 4 == 0) {
        ASSERT_TRUE(engine_->Delete(key).ok());
      } else {
        value = std::to_string(step) + std::string(random() % 30, 'v');
        ASSERT_TRUE(engine_->Put(key, *value).ok());
      }
      history[key].push_back({engine_->LastSequence(), value});
    } else {
      ASSERT_TRUE(engine_->Put("f/" + std::to_string(random() % 500),
                               std::string(20, 'v'))
                      .ok());
    }
    if (random() % 600 == 0) {
      ASSERT_NO_FATAL_FAILURE(Reopen());
      ASSERT_NO_FATAL_FAILURE(check());
    }
  }
  ASSERT_NO_FATAL_FAILURE(check());
  EXPECT_GE(engine_->Stats().size(), 3u);
  ASSERT_NO_FATAL_FAILURE(Reopen());
  ASSERT_NO_FATAL_FAILURE(check());
}

INSTANTIATE_TEST_SUITE_P(Seeds, ModelTest, testing::Values(1, 2, 3));

}  // namespace
}  // namespace lsm
