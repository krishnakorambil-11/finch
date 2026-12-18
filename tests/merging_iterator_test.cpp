#include "iterator.h"

#include <gtest/gtest.h>

#include <algorithm>
#include <cstddef>
#include <memory>
#include <random>
#include <string>
#include <utility>
#include <vector>

namespace lsm {
namespace {

// Entries from a list, failing after `fail_after` of them if that is set.
class ListIterator final : public EntryIterator {
 public:
  explicit ListIterator(std::vector<Entry> entries,
                        std::size_t fail_after = SIZE_MAX)
      : entries_(std::move(entries)), fail_after_(fail_after) {}

  void SeekToFirst() override { position_ = 0; }
  void Seek(std::string_view key) override {
    position_ = 0;
    while (position_ < entries_.size() && entries_[position_].key < key) {
      ++position_;
    }
  }
  void Next() override { ++position_; }
  bool Valid() const override {
    return position_ < entries_.size() && position_ < fail_after_;
  }
  const Entry& entry() const override { return entries_[position_]; }
  Status status() const override {
    return position_ >= fail_after_ && position_ < entries_.size()
               ? Status::Error("disk on fire")
               : Status::Ok();
  }

 private:
  std::vector<Entry> entries_;
  std::size_t fail_after_;
  std::size_t position_ = 0;
};

bool InOrder(const Entry& a, const Entry& b) {
  return IsBefore(a.key, a.sequence, b.key, b.sequence);
}

std::vector<Entry> ReadAll(EntryIterator& it, Status* status = nullptr) {
  std::vector<Entry> entries;
  for (it.SeekToFirst(); it.Valid(); it.Next()) entries.push_back(it.entry());
  if (status != nullptr) *status = it.status();
  return entries;
}

// Random entries: few keys, so most have several versions.
std::vector<Entry> RandomEntries(std::mt19937& random, std::size_t count) {
  std::vector<Entry> entries;
  for (std::size_t i = 0; i < count; ++i) {
    const bool deleted = random() % 4 == 0;
    entries.push_back({std::to_string(random() % 50), i + 1,
                       deleted ? EntryType::kTombstone : EntryType::kValue,
                       deleted ? "" : std::to_string(i)});
  }
  return entries;
}

TEST(MergingIterator, NoSourcesIsEmpty) {
  const auto it = NewMergingIterator({});
  Status status = Status::Error("unset");
  EXPECT_TRUE(ReadAll(*it, &status).empty());
  EXPECT_TRUE(status.ok());
}

TEST(MergingIterator, GivesEveryEntryInOrder) {
  std::mt19937 random(7);
  for (int round = 0; round < 200; ++round) {
    SCOPED_TRACE(round);
    std::vector<Entry> all = RandomEntries(random, random() % 300);
    // Deal them out to a random number of sources, some maybe empty.
    std::vector<std::vector<Entry>> parts(1 + random() % 6);
    for (const Entry& entry : all) {
      parts[random() % parts.size()].push_back(entry);
    }
    std::vector<std::unique_ptr<EntryIterator>> sources;
    for (auto& part : parts) {
      std::sort(part.begin(), part.end(), InOrder);
      sources.push_back(std::make_unique<ListIterator>(part));
    }
    std::sort(all.begin(), all.end(), InOrder);

    const auto it = NewMergingIterator(std::move(sources));
    Status status = Status::Error("unset");
    const std::vector<Entry> merged = ReadAll(*it, &status);
    ASSERT_TRUE(status.ok());
    ASSERT_EQ(merged.size(), all.size());
    for (std::size_t i = 0; i < all.size(); ++i) {
      EXPECT_EQ(merged[i].key, all[i].key);
      EXPECT_EQ(merged[i].sequence, all[i].sequence);
      EXPECT_EQ(merged[i].value, all[i].value);
    }
  }
}

TEST(MergingIterator, SeeksToTheFirstKeyAtOrAfter) {
  std::vector<std::unique_ptr<EntryIterator>> sources;
  sources.push_back(std::make_unique<ListIterator>(std::vector<Entry>{
      {"b", 5, EntryType::kValue, ""}, {"d", 1, EntryType::kValue, ""}}));
  sources.push_back(std::make_unique<ListIterator>(std::vector<Entry>{
      {"b", 9, EntryType::kValue, ""}, {"c", 2, EntryType::kValue, ""}}));
  const auto it = NewMergingIterator(std::move(sources));
  it->Seek("b");
  ASSERT_TRUE(it->Valid());
  EXPECT_EQ(it->entry().sequence, 9u);  // Newest version first.
  it->Seek("bb");
  ASSERT_TRUE(it->Valid());
  EXPECT_EQ(it->entry().key, "c");
  it->Seek("e");
  EXPECT_FALSE(it->Valid());
  EXPECT_TRUE(it->status().ok());
}

// A source that stops with an error must not look like one that ran out.
TEST(MergingIterator, AFailingSourceStopsEverything) {
  std::mt19937 random(8);
  std::vector<Entry> a = RandomEntries(random, 100);
  std::vector<Entry> b = RandomEntries(random, 100);
  for (Entry& entry : b) entry.sequence += 1000;
  std::sort(a.begin(), a.end(), InOrder);
  std::sort(b.begin(), b.end(), InOrder);
  for (const std::size_t fail_after : {0, 1, 50, 99}) {
    SCOPED_TRACE(fail_after);
    std::vector<std::unique_ptr<EntryIterator>> sources;
    sources.push_back(std::make_unique<ListIterator>(a));
    sources.push_back(std::make_unique<ListIterator>(b, fail_after));
    const auto it = NewMergingIterator(std::move(sources));
    Status status = Status::Ok();
    const std::vector<Entry> merged = ReadAll(*it, &status);
    EXPECT_FALSE(status.ok());
    EXPECT_EQ(status.message(), "disk on fire");
    EXPECT_LT(merged.size(), a.size() + b.size());
  }
}

}  // namespace
}  // namespace lsm
