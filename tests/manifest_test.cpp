#include "manifest.h"

#include <gtest/gtest.h>

#include <cstddef>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <memory>
#include <set>
#include <string>
#include <string_view>

#include "wal_record.h"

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

TableInfo Table(std::uint64_t number, std::uint32_t level = 0) {
  return {number, level, 1000 * number, "key" + std::to_string(number),
          "key" + std::to_string(number) + "z"};
}

// A flush: one new table, and the log it came from is no longer needed.
ManifestEdit Flush(std::uint64_t table, std::uint64_t sequence) {
  ManifestEdit edit;
  edit.next_file_number = table + 1;
  edit.log_number = table + 1;
  edit.last_sequence = sequence;
  edit.added.push_back(Table(table));
  return edit;
}

std::string Record(const ManifestEdit& edit) {
  std::string log;
  EXPECT_TRUE(AppendWalRecord(log, EncodeManifestEdit(edit)));
  return log;
}

class ManifestTest : public testing::Test {
 protected:
  void SetUp() override {
    folder_ = fs::path(testing::TempDir()) /
              (std::string("lsm_manifest_") +
               testing::UnitTest::GetInstance()->current_test_info()->name());
    fs::remove_all(folder_);
    fs::create_directories(folder_);
  }
  void TearDown() override {
    manifest_.reset();
    std::error_code ignored;
    fs::remove_all(folder_, ignored);
  }

  // Closing only closes the file, so to the files this is the same as a crash.
  Status Reopen() {
    manifest_.reset();
    return Manifest::Open(folder_, manifest_);
  }

  std::set<std::string> Files() const {
    std::set<std::string> names;
    for (const auto& file : fs::directory_iterator(folder_)) {
      names.insert(file.path().filename().string());
    }
    return names;
  }

  // Start over with a folder holding only this manifest.
  void UseManifest(std::string_view contents) {
    manifest_.reset();
    fs::remove_all(folder_);
    fs::create_directories(folder_);
    WriteAll(folder_ / "000001.manifest", contents);
  }

  fs::path folder_;
  std::unique_ptr<Manifest> manifest_;
};

TEST(ManifestEditTest, EncodingRoundTrips) {
  ManifestEdit edit;
  edit.log_number = 7;
  edit.next_file_number = 1ULL << 40;
  edit.last_sequence = ~0ULL;
  edit.removed = {3, 4};
  edit.added = {Table(5, 2), {6, 1, 0, std::string("a\0b", 3), ""}};
  ManifestEdit decoded;
  ASSERT_TRUE(DecodeManifestEdit(EncodeManifestEdit(edit), decoded));
  EXPECT_EQ(decoded.log_number, edit.log_number);
  EXPECT_EQ(decoded.next_file_number, edit.next_file_number);
  EXPECT_EQ(decoded.last_sequence, edit.last_sequence);
  EXPECT_EQ(decoded.removed, edit.removed);
  EXPECT_EQ(decoded.added, edit.added);

  ASSERT_TRUE(DecodeManifestEdit("", decoded));
  EXPECT_FALSE(decoded.log_number.has_value());
  EXPECT_TRUE(decoded.added.empty());
}

TEST(ManifestEditTest, RejectsCutOffAndUnknownFields) {
  ManifestEdit edit = Flush(1, 10);
  const std::string encoded = EncodeManifestEdit(edit);
  ManifestEdit decoded;
  for (std::size_t size = 1; size < encoded.size(); ++size) {
    // Some cut-off points land between fields and decode as a smaller edit,
    // but none may decode as the whole edit.
    if (DecodeManifestEdit(encoded.substr(0, size), decoded)) {
      EXPECT_NE(decoded.added, edit.added) << "size " << size;
    }
  }
  EXPECT_FALSE(DecodeManifestEdit(encoded + "\x09", decoded));
  EXPECT_FALSE(DecodeManifestEdit(std::string(1, '\0'), decoded));
}

TEST(ManifestEditTest, ImpossibleEditsChangeNothing) {
  ManifestState state;
  ASSERT_TRUE(ApplyManifestEdit(Flush(1, 10), state).ok());
  const ManifestState before = state;

  ManifestEdit remove_missing;
  remove_missing.removed = {9};
  ManifestEdit add_twice;
  add_twice.added = {Table(1)};
  ManifestEdit not_handed_out;
  not_handed_out.added = {Table(5)};
  ManifestEdit backwards_log;
  backwards_log.log_number = 1;
  ManifestEdit backwards_file;
  backwards_file.next_file_number = 1;
  ManifestEdit backwards_sequence;
  backwards_sequence.last_sequence = 9;
  ManifestEdit keys_reversed;
  keys_reversed.next_file_number = 10;
  keys_reversed.added = {{3, 0, 1, "b", "a"}};
  // A good part first, to show it doesn't half-apply.
  ManifestEdit partly_bad = Flush(2, 20);
  partly_bad.removed = {9};

  for (const ManifestEdit& edit :
       {remove_missing, add_twice, not_handed_out, backwards_log,
        backwards_file, backwards_sequence, keys_reversed, partly_bad}) {
    EXPECT_FALSE(ApplyManifestEdit(edit, state).ok());
    EXPECT_EQ(state, before);
  }
}

TEST(ManifestEditTest, RemovesBeforeAdding) {
  // A merge replaces tables with new ones in a single change.
  ManifestState state;
  ASSERT_TRUE(ApplyManifestEdit(Flush(1, 10), state).ok());
  ASSERT_TRUE(ApplyManifestEdit(Flush(2, 20), state).ok());
  ManifestEdit merge;
  merge.next_file_number = 4;
  merge.removed = {1, 2};
  merge.added = {Table(3, 1)};
  ASSERT_TRUE(ApplyManifestEdit(merge, state).ok());
  ASSERT_EQ(state.tables.size(), 1u);
  EXPECT_EQ(state.tables.at(3), Table(3, 1));
}

TEST_F(ManifestTest, StartsEmpty) {
  ASSERT_TRUE(Reopen().ok());
  EXPECT_EQ(manifest_->state(), ManifestState{});
  ASSERT_TRUE(Reopen().ok());
  EXPECT_EQ(manifest_->state(), ManifestState{});
}

TEST_F(ManifestTest, ChangesSurviveReopening) {
  ASSERT_TRUE(Reopen().ok());
  ASSERT_TRUE(manifest_->Save(Flush(1, 10)).ok());
  ASSERT_TRUE(manifest_->Save(Flush(2, 25)).ok());
  ManifestEdit remove;
  remove.removed = {1};
  ASSERT_TRUE(manifest_->Save(remove).ok());
  const ManifestState saved = manifest_->state();
  EXPECT_EQ(saved.tables.size(), 1u);
  EXPECT_EQ(saved.last_sequence, 25u);

  for (int i = 0; i < 3; ++i) {
    ASSERT_TRUE(Reopen().ok());
    EXPECT_EQ(manifest_->state(), saved);
    // Each opening starts the next file and deletes the old one.
    EXPECT_EQ(Files(), std::set<std::string>{"00000" + std::to_string(i + 2) +
                                             ".manifest"});
  }
}

TEST_F(ManifestTest, RejectedChangeIsNotSaved) {
  ASSERT_TRUE(Reopen().ok());
  ASSERT_TRUE(manifest_->Save(Flush(1, 10)).ok());
  const ManifestState before = manifest_->state();
  ManifestEdit bad;
  bad.removed = {9};
  EXPECT_FALSE(manifest_->Save(bad).ok());
  EXPECT_EQ(manifest_->state(), before);
  ASSERT_TRUE(manifest_->Save(Flush(2, 20)).ok());

  ASSERT_TRUE(Reopen().ok());
  EXPECT_EQ(manifest_->state().tables.size(), 2u);
}

TEST_F(ManifestTest, UnfinishedLastChangeIsDropped) {
  ManifestState after_first;
  ASSERT_TRUE(ApplyManifestEdit(Flush(1, 10), after_first).ok());
  const std::string first = Record(Flush(1, 10));
  const std::string second = Record(Flush(2, 20));
  for (std::size_t size = 0; size < second.size(); ++size) {
    UseManifest(first + second.substr(0, size));
    ASSERT_TRUE(Reopen().ok()) << "size " << size;
    EXPECT_EQ(manifest_->state(), after_first) << "size " << size;
  }
}

TEST_F(ManifestTest, DamageBeforeTheEndFails) {
  const std::string first = Record(Flush(1, 10));
  const std::string last = Record(Flush(2, 20));
  for (std::size_t bit = 0; bit < first.size() * 8; ++bit) {
    std::string damaged = first;
    damaged[bit / 8] ^= static_cast<char>(1 << (bit % 8));
    UseManifest(damaged + last);
    EXPECT_FALSE(Reopen().ok()) << "bit " << bit;
    // Left as it was, for someone to look at.
    EXPECT_EQ(Files(), std::set<std::string>{"000001.manifest"});
    EXPECT_EQ(ReadAll(folder_ / "000001.manifest"), damaged + last);
  }
}

TEST_F(ManifestTest, ImpossibleChangeOnDiskFails) {
  ManifestEdit remove_missing;
  remove_missing.removed = {9};
  UseManifest(Record(Flush(1, 10)) + Record(remove_missing));
  const Status status = Reopen();
  EXPECT_FALSE(status.ok());
  EXPECT_NE(status.message().find("impossible change"), std::string::npos)
      << status.message();
}

TEST_F(ManifestTest, NewestFileWinsAndLeftoversAreCleared) {
  // A crash after the new file got its name but before the old one was
  // deleted, while an even newer file was half written.
  WriteAll(folder_ / "000004.manifest", Record(Flush(1, 10)));
  WriteAll(folder_ / "000005.manifest",
           Record(Flush(1, 10)) + Record(Flush(2, 20)));
  WriteAll(folder_ / "000006.manifest.tmp", "half written");
  ASSERT_TRUE(Reopen().ok());
  EXPECT_EQ(manifest_->state().tables.size(), 2u);
  EXPECT_EQ(Files(), std::set<std::string>{"000006.manifest"});
}

}  // namespace
}  // namespace lsm
