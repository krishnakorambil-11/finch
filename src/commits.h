// Git commits, to search alongside the debug history.
//
// Keys:
//
//   commit/<repo>/<hash>                    a commit's message, time and files
//   idx/commit/<word>/<time>/<repo>/<hash>  one per word in the commit
//
// The time is zero-padded seconds, so the index lists a word's commits oldest
// to newest. Only the newest version of a commit is kept: commits don't
// change, and saving one again just replaces it.
//
// A commit and its index entries are always written in one batch.
#pragma once

#include <cstddef>
#include <cstdint>
#include <mutex>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "engine.h"
#include "status.h"

namespace lsm {

struct Commit {
  std::string repo = {};   // A name for the repository, like "finch".
  std::string hash = {};   // Lowercase hex.
  std::int64_t time = 0;   // When it was committed: seconds since 1970, UTC.
  std::string message = {};
  std::vector<std::string> files = {};  // The files it changed.

  bool operator==(const Commit&) const = default;
};

// Safe to use from several threads.
class Commits {
 public:
  // A commit is indexed under at most this many words.
  static constexpr std::size_t kMaxWords = 200;

  explicit Commits(Engine& engine) : engine_(engine) {}

  // Save `commit`, replacing any saved one with the same repo and hash.
  // `added` says whether it is new.
  Status Add(const Commit& commit, bool& added);

  // The commit, or nothing if it isn't saved.
  Status Read(std::string_view repo, std::string_view hash,
              std::optional<Commit>& commit) const;

  // Commits whose message or files contain every word in `query`, newest
  // first, at most `limit` of them. Only those in `repo`, unless it is empty.
  Status Search(std::string_view query, std::string_view repo,
                std::size_t limit, std::vector<Commit>& commits) const;

 private:
  Engine& engine_;
  std::mutex mutex_;
};

}  // namespace lsm
