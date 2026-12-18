#include <utility>

#include "iterator.h"

namespace lsm {
namespace {

// Picks the earliest entry among the sources each time. Merges combine a
// handful of tables, so looking at every source beats keeping a heap.
class MergingIterator final : public EntryIterator {
 public:
  explicit MergingIterator(std::vector<std::unique_ptr<EntryIterator>> sources)
      : sources_(std::move(sources)) {}

  void SeekToFirst() override {
    for (const auto& source : sources_) source->SeekToFirst();
    PickCurrent();
  }
  void Seek(std::string_view key) override {
    for (const auto& source : sources_) source->Seek(key);
    PickCurrent();
  }
  void Next() override {
    current_->Next();
    PickCurrent();
  }
  bool Valid() const override { return current_ != nullptr; }
  const Entry& entry() const override { return current_->entry(); }
  Status status() const override { return status_; }

 private:
  void PickCurrent() {
    current_ = nullptr;
    for (const auto& source : sources_) {
      if (!source->Valid()) {
        // One source failing makes the whole result incomplete.
        if (Status status = source->status(); !status.ok()) {
          status_ = std::move(status);
          current_ = nullptr;
          return;
        }
        continue;
      }
      const Entry& entry = source->entry();
      if (current_ == nullptr ||
          IsBefore(entry.key, entry.sequence, current_->entry().key,
                   current_->entry().sequence)) {
        current_ = source.get();
      }
    }
  }

  std::vector<std::unique_ptr<EntryIterator>> sources_;
  EntryIterator* current_ = nullptr;
  Status status_ = Status::Ok();
};

}  // namespace

std::unique_ptr<EntryIterator> NewMergingIterator(
    std::vector<std::unique_ptr<EntryIterator>> sources) {
  return std::make_unique<MergingIterator>(std::move(sources));
}

}  // namespace lsm
