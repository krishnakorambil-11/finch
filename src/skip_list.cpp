#include "skip_list.h"

#include <cassert>
#include <limits>
#include <memory>
#include <utility>

namespace lsm {

// A node of height h is linked into levels 0 to h-1. Level 0 holds every node;
// each level above holds about a quarter of the one below, so a search can
// skip most of the list.
struct SkipList::Node {
  Node(Entry e, int height)
      : entry(std::move(e)),
        next(std::make_unique<std::atomic<Node*>[]>(
            static_cast<std::size_t>(height))) {}

  // Release and acquire pair up: a reader that sees a node through a link also
  // sees everything written to that node before it was linked.
  Node* Next(int level) const {
    return next[static_cast<std::size_t>(level)].load(
        std::memory_order_acquire);
  }
  void SetNext(int level, Node* node) {
    next[static_cast<std::size_t>(level)].store(node,
                                                std::memory_order_release);
  }

  const Entry entry;
  const std::unique_ptr<std::atomic<Node*>[]> next;
};

namespace {

bool IsBefore(const Entry& entry, std::string_view key,
              std::uint64_t sequence) {
  const int order = std::string_view(entry.key).compare(key);
  return order < 0 || (order == 0 && entry.sequence > sequence);
}

}  // namespace

SkipList::SkipList()
    : head_(new Node({"", 0, EntryType::kValue, ""}, kMaxHeight)) {}

SkipList::~SkipList() {
  Node* node = head_;
  while (node != nullptr) {
    Node* const next = node->Next(0);
    delete node;
    node = next;
  }
}

int SkipList::RandomHeight() {
  std::uniform_int_distribution<int> one_in_four(0, 3);
  int height = 1;
  while (height < kMaxHeight && one_in_four(random_) == 0) ++height;
  return height;
}

SkipList::Node* SkipList::FindAtOrAfter(std::string_view key,
                                        std::uint64_t sequence,
                                        Node** previous) const {
  Node* node = head_;
  int level = height_.load(std::memory_order_relaxed) - 1;
  while (true) {
    Node* const next = node->Next(level);
    if (next != nullptr && IsBefore(next->entry, key, sequence)) {
      node = next;
      continue;
    }
    if (previous != nullptr) previous[level] = node;
    if (level == 0) return next;
    --level;
  }
}

void SkipList::Insert(Entry entry) {
  Node* previous[kMaxHeight];
  [[maybe_unused]] const Node* const at =
      FindAtOrAfter(entry.key, entry.sequence, previous);
  assert(at == nullptr || at->entry.key != entry.key ||
         at->entry.sequence != entry.sequence);

  const int height = RandomHeight();
  const int old_height = height_.load(std::memory_order_relaxed);
  if (height > old_height) {
    for (int level = old_height; level < height; ++level) {
      previous[level] = head_;
    }
    // A reader may see the new height before the node is linked. It then finds
    // nothing on the new levels and drops down, which is still correct.
    height_.store(height, std::memory_order_relaxed);
  }

  // Finish the node before linking it, and link from the bottom up, so readers
  // never reach a half-built node.
  Node* const node = new Node(std::move(entry), height);
  for (int level = 0; level < height; ++level) {
    node->SetNext(level, previous[level]->Next(level));
  }
  for (int level = 0; level < height; ++level) {
    previous[level]->SetNext(level, node);
  }
}

const Entry* SkipList::Find(std::string_view key,
                            std::uint64_t max_sequence) const {
  const Node* const node = FindAtOrAfter(key, max_sequence, nullptr);
  if (node == nullptr || node->entry.key != key) return nullptr;
  return &node->entry;
}

const Entry& SkipList::Iterator::entry() const {
  assert(Valid());
  return node_->entry;
}

void SkipList::Iterator::Next() {
  assert(Valid());
  node_ = node_->Next(0);
}

void SkipList::Iterator::SeekToFirst() { node_ = list_.head_->Next(0); }

void SkipList::Iterator::Seek(std::string_view key) {
  node_ = list_.FindAtOrAfter(
      key, std::numeric_limits<std::uint64_t>::max(), nullptr);
}

}  // namespace lsm
