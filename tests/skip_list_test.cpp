#include "skip_list.h"

#include <gtest/gtest.h>

#include <atomic>
#include <cstdint>
#include <iterator>
#include <limits>
#include <map>
#include <random>
#include <string>
#include <string_view>
#include <thread>
#include <utility>
#include <vector>

namespace lsm {
namespace {

constexpr std::uint64_t kNewest = std::numeric_limits<std::uint64_t>::max();

void Put(SkipList& list, std::string key, std::uint64_t sequence,
         std::string value) {
  list.Insert({std::move(key), sequence, EntryType::kValue, std::move(value)});
}

TEST(SkipList, EmptyListFindsNothing) {
  const SkipList list;
  EXPECT_EQ(list.Find("a", kNewest), nullptr);
  SkipList::Iterator it(list);
  it.SeekToFirst();
  EXPECT_FALSE(it.Valid());
  it.Seek("a");
  EXPECT_FALSE(it.Valid());
}

TEST(SkipList, FindsEachVersionAsOfItsTime) {
  SkipList list;
  Put(list, "bug", 10, "open");
  Put(list, "bug", 20, "fixed");
  list.Insert({"bug", 30, EntryType::kTombstone, ""});

  EXPECT_EQ(list.Find("bug", 9), nullptr);
  EXPECT_EQ(list.Find("bug", 10)->value, "open");
  EXPECT_EQ(list.Find("bug", 19)->value, "open");
  EXPECT_EQ(list.Find("bug", 20)->value, "fixed");
  // The delete is reported, not hidden, and older versions are still there.
  EXPECT_EQ(list.Find("bug", kNewest)->type, EntryType::kTombstone);
  EXPECT_EQ(list.Find("bug", 29)->value, "fixed");
}

TEST(SkipList, DoesNotConfuseSimilarKeys) {
  SkipList list;
  Put(list, "ab", 1, "x");
  EXPECT_EQ(list.Find("a", kNewest), nullptr);
  EXPECT_EQ(list.Find("abc", kNewest), nullptr);
  EXPECT_EQ(list.Find("", kNewest), nullptr);
}

TEST(SkipList, SeekFindsTheStartOfAPrefix) {
  SkipList list;
  Put(list, "idx/merge/7", 1, "");
  Put(list, "idx/segfault/142", 2, "");
  Put(list, "idx/segfault/90", 3, "");
  Put(list, "idx/timeout/5", 4, "");

  std::vector<std::string> found;
  const std::string_view prefix = "idx/segfault/";
  SkipList::Iterator it(list);
  for (it.Seek(prefix); it.Valid() && it.entry().key.starts_with(prefix);
       it.Next()) {
    found.push_back(it.entry().key);
  }
  EXPECT_EQ(found,
            (std::vector<std::string>{"idx/segfault/142", "idx/segfault/90"}));
}

// Do random writes to the skip list and to a std::map, then check that they
// agree on everything. Keys include zero and high-bit bytes.
TEST(SkipList, MatchesASimpleMapUnderRandomWrites) {
  std::mt19937 random(12345);
  const auto random_key = [&random] {
    const std::string_view alphabet("\x00\x01"
                                    "ab\x7f\x80\xff",
                                    7);
    std::string key(random() % 4, '\0');
    for (char& c : key) c = alphabet[random() % alphabet.size()];
    return key;
  };

  SkipList list;
  std::map<std::string, std::map<std::uint64_t, Entry>> expected;
  constexpr std::uint64_t kWrites = 5000;
  for (std::uint64_t sequence = 1; sequence <= kWrites; ++sequence) {
    Entry entry{random_key(), sequence, EntryType::kValue,
                std::to_string(sequence)};
    if (random() % 5 == 0) {
      entry.type = EntryType::kTombstone;
      entry.value.clear();
    }
    expected[entry.key].emplace(sequence, entry);
    list.Insert(entry);
  }

  for (int i = 0; i < 20000; ++i) {
    const std::string key = random_key();
    const std::uint64_t at = random() % (kWrites + 2);
    const Entry* const found = list.Find(key, at);

    const auto& versions = expected[key];
    const auto after = versions.upper_bound(at);
    if (after == versions.begin()) {
      EXPECT_EQ(found, nullptr);
    } else {
      const Entry& want = std::prev(after)->second;
      ASSERT_NE(found, nullptr);
      EXPECT_EQ(found->key, key);
      EXPECT_EQ(found->sequence, want.sequence);
      EXPECT_EQ(found->type, want.type);
      EXPECT_EQ(found->value, want.value);
    }
  }

  SkipList::Iterator it(list);
  it.SeekToFirst();
  for (const auto& [key, versions] : expected) {
    for (auto v = versions.rbegin(); v != versions.rend(); ++v, it.Next()) {
      ASSERT_TRUE(it.Valid());
      EXPECT_EQ(it.entry().key, key);
      EXPECT_EQ(it.entry().sequence, v->first);
    }
  }
  EXPECT_FALSE(it.Valid());
}

// The thread sanitizer runs this too, and reports unsafe memory sharing even
// when the results happen to be right.
TEST(SkipList, CanBeReadDuringWrites) {
  constexpr std::uint64_t kWrites = 20000;
  const auto key_for = [](std::uint64_t sequence) {
    return std::to_string(sequence * 7919 % 1000);
  };

  SkipList list;
  std::atomic<std::uint64_t> last_written{0};
  std::atomic<int> missing{0};
  std::atomic<int> out_of_order{0};

  std::vector<std::thread> readers;
  for (unsigned seed = 1; seed <= 3; ++seed) {
    readers.emplace_back([&, seed] {
      std::mt19937 random(seed);
      std::uint64_t last = 0;
      while (last < kWrites) {
        last = last_written.load(std::memory_order_acquire);
        if (last == 0) continue;
        for (int i = 0; i < 50; ++i) {
          const std::uint64_t sequence = random() % last + 1;
          const Entry* const found = list.Find(key_for(sequence), sequence);
          if (found == nullptr || found->value != std::to_string(sequence)) {
            ++missing;
          }
        }
        SkipList::Iterator it(list);
        it.Seek(key_for(random()));
        for (int i = 0; i < 50 && it.Valid(); ++i) {
          const Entry& before = it.entry();
          it.Next();
          if (!it.Valid()) break;
          const Entry& after = it.entry();
          if (before.key > after.key || (before.key == after.key &&
                                         before.sequence <= after.sequence)) {
            ++out_of_order;
          }
        }
      }
    });
  }

  for (std::uint64_t sequence = 1; sequence <= kWrites; ++sequence) {
    Put(list, key_for(sequence), sequence, std::to_string(sequence));
    last_written.store(sequence, std::memory_order_release);
  }
  for (std::thread& reader : readers) reader.join();

  EXPECT_EQ(missing, 0);
  EXPECT_EQ(out_of_order, 0);
}

}  // namespace
}  // namespace lsm
