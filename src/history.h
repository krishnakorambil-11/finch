// The debug history: records of bugs, and a keyword index to find them.
//
// Keys:
//
//   debug/<id>               a record, as named fields; every version is kept
//   idx/debug/<word>/<id>    one per word in the record's current version
//   meta/next_debug_id       the next id to hand out
//
// Ids are numbers, zero-padded so that key order is creation order.
//
// A record and its index entries are always written in one batch. So a
// search never finds a record by a word it no longer contains, and never
// misses one by a word it does, even after a crash.
#pragma once

#include <cstddef>
#include <cstdint>
#include <map>
#include <mutex>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "engine.h"
#include "status.h"
#include "write_batch.h"

namespace lsm {

// A record's contents, by field name: error, cause, fix, repo, and so on.
// The history doesn't require any particular fields.
using Fields = std::map<std::string, std::string>;

// `base` with what the history needs: debug/ keeps every version.
Options HistoryOptions(Options base = {});

// The words text is indexed under: lowercase runs of letters and digits, 2 to
// 40 characters long, without very common words. Each once, in order of
// first appearance.
std::vector<std::string> Words(std::string_view text);

// Safe to use from several threads. Each change reads the record's current
// version first, so changes are made one at a time. Only one History should
// use an engine.
class History {
 public:
  // A record is indexed under at most this many words.
  static constexpr std::size_t kMaxWords = 200;

  explicit History(Engine& engine) : engine_(engine) {}

  // Save a new record, and set `id` to its id.
  Status Create(const Fields& fields, std::string& id);
  // Replace a record's fields. The old version stays in its history.
  Status Update(std::string_view id, const Fields& fields);
  // The current version, or nothing if there is no such record or it was
  // deleted.
  Status Read(std::string_view id, std::optional<Fields>& fields) const;

  struct Version {
    std::uint64_t sequence;
    bool deleted;
    Fields fields;  // Empty if deleted.
  };
  // Every version of a record, newest first.
  Status Versions(std::string_view id, std::vector<Version>& versions) const;

  // Hide a record from reads and searches. Its history stays, so it can be
  // restored.
  Status Delete(std::string_view id);
  // Remove a record from every file for good: every version, and every
  // index entry it ever had. Unlike Delete, it can't be restored. Meant for
  // the user alone, with nothing else using the engine.
  Status Purge(std::string_view id);

  // Make the version that was current as of `sequence` current again.
  Status Restore(std::string_view id, std::uint64_t sequence);

  // The ids of records containing every word in `query`, newest first, at
  // most `limit` of them. Each word is looked up separately, so a change made
  // during a search may be seen for some words and not others.
  Status Search(std::string_view query, std::size_t limit,
                std::vector<std::string>& ids) const;

 private:
  // Write `fields` as the current version, updating the index from the words
  // of `old` (the version being replaced, if any). `extra` is added to the
  // same batch.
  Status Save(std::string_view id, const std::optional<Fields>& old,
              const Fields& fields, WriteBatch extra = {});

  Engine& engine_;
  std::mutex mutex_;
};

}  // namespace lsm
