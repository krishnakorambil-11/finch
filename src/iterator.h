// Reading entries in order, from one source or several merged together.
#pragma once

#include <memory>
#include <string_view>
#include <vector>

#include "entry.h"
#include "status.h"

namespace lsm {

// Walks entries in the order IsBefore defines: by key, then newest first.
class EntryIterator {
 public:
  virtual ~EntryIterator() = default;

  // Move to the first entry.
  virtual void SeekToFirst() = 0;
  // Move to the newest version of the first key at or after `key`.
  virtual void Seek(std::string_view key) = 0;
  // Only while Valid().
  virtual void Next() = 0;
  virtual bool Valid() const = 0;
  // Only while Valid(). Stays the same until the next move.
  virtual const Entry& entry() const = 0;

  // Not Valid() can mean the end, or that something couldn't be read. Check
  // this before treating it as the end: stopping early would look exactly like
  // a source with fewer entries, and a merge would quietly lose the rest.
  virtual Status status() const = 0;
};

// All entries of `sources`, in order. A position (key and sequence number)
// must not appear in more than one source. Stops at the first source that
// fails, and reports its error.
std::unique_ptr<EntryIterator> NewMergingIterator(
    std::vector<std::unique_ptr<EntryIterator>> sources);

}  // namespace lsm
