// The stage 3 check: under random operations, the engine always gives the
// same answers as a plain std::map, however its data is spread between skip
// lists, levels, and restarts.
#include <gtest/gtest.h>

#include <cstdint>
#include <filesystem>
#include <map>
#include <memory>
#include <optional>
#include <random>
#include <string>

#include "engine.h"
#include "write_batch.h"

namespace lsm {
namespace {

namespace fs = std::filesystem;

class ModelTest : public testing::TestWithParam<std::uint32_t> {
 protected:
  void SetUp() override {
    folder_ = fs::path(testing::TempDir()) /
              ("lsm_model_" + std::to_string(GetParam()));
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
    const Status status = Engine::Open(folder_, options, engine_);
    ASSERT_TRUE(status.ok()) << status.message();
  }

  void ExpectSame(const std::map<std::string, std::string>& model,
                  int key_count) {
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

INSTANTIATE_TEST_SUITE_P(Seeds, ModelTest, testing::Values(1, 2, 3));

}  // namespace
}  // namespace lsm
