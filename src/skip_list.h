// The sorted, in-memory home of recent writes.
//
// Entries are sorted by key, and versions of the same key from newest to
// oldest. Nothing is ever changed or removed: an update or a delete is a new
// entry with a higher sequence number.
//
// Threads: one thread may insert while any number read, without locks.
// Inserts must not overlap each other.
#pragma once

#include <atomic>
#include <cstdint>
#include <random>
#include <string>
#include <string_view>

namespace lsm {

enum class EntryType : std::uint8_t {
  kValue,
  kTombstone,  // Marks the key as deleted.
};

struct Entry {
  std::string key;
  std::uint64_t sequence;
  EntryType type;
  std::string value;
};

class SkipList {
  struct Node;

 public:
  SkipList();
  ~SkipList();
  SkipList(const SkipList&) = delete;
  SkipList& operator=(const SkipList&) = delete;

  // The same key and sequence number must not be inserted twice.
  void Insert(Entry entry);

  // The newest version of `key` whose sequence number is at most
  // `max_sequence`, or null if there is none. This can be a tombstone, which
  // callers must treat as "deleted", not as "look somewhere older".
  // The entry stays valid for as long as the skip list does.
  const Entry* Find(std::string_view key, std::uint64_t max_sequence) const;

  // Walks the entries in order. Entries inserted along the way may or may not
  // be seen.
  class Iterator {
   public:
    // Starts before the first entry; call a Seek function first.
    explicit Iterator(const SkipList& list) : list_(list) {}

    bool Valid() const { return node_ != nullptr; }
    const Entry& entry() const;
    void Next();
    void SeekToFirst();
    // Move to the newest version of the first key at or after `key`.
    void Seek(std::string_view key);

   private:
    const SkipList& list_;
    const Node* node_ = nullptr;
  };

 private:
  static constexpr int kMaxHeight = 12;

  // The first node at or after this position. If `previous` is given, it is
  // filled with the node before that position at every level.
  Node* FindAtOrAfter(std::string_view key, std::uint64_t sequence,
                      Node** previous) const;
  int RandomHeight();

  Node* const head_;
  std::atomic<int> height_{1};
  std::minstd_rand random_;  // Used only by Insert.
};

}  // namespace lsm
