#include "commits.h"

#include <algorithm>
#include <charconv>
#include <cstdio>
#include <set>
#include <utility>

#include "records.h"
#include "write_batch.h"

namespace lsm {
namespace {

constexpr std::string_view kRecordPrefix = "commit/";
constexpr std::string_view kIndexPrefix = "idx/commit/";
// Twelve digits of seconds reach the year 33658.
constexpr std::int64_t kMaxTime = 999'999'999'999;

bool IsHex(char c) { return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'); }

bool IsNameChar(char c) {
  return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
         (c >= '0' && c <= '9') || c == '.' || c == '_' || c == '-';
}

// Repo names and hashes are plain, so that they can't reach into other keys.
Status CheckRepo(std::string_view repo) {
  if (repo.empty() || repo.size() > 100 ||
      !std::all_of(repo.begin(), repo.end(), IsNameChar) ||
      repo.find_first_not_of('.') == std::string_view::npos) {
    return Status::Error("not a repo name: " + std::string(repo));
  }
  return Status::Ok();
}

Status CheckName(std::string_view repo, std::string_view hash) {
  if (Status status = CheckRepo(repo); !status.ok()) return status;
  if (hash.size() < 4 || hash.size() > 64 ||
      !std::all_of(hash.begin(), hash.end(), IsHex)) {
    return Status::Error("not a commit hash: " + std::string(hash));
  }
  return Status::Ok();
}

std::string RecordKey(std::string_view repo, std::string_view hash) {
  return std::string(kRecordPrefix) + std::string(repo) + "/" +
         std::string(hash);
}

// What follows the word in an index key.
std::string IndexId(const Commit& commit) {
  char time[16];
  std::snprintf(time, sizeof(time), "%012lld",
                static_cast<long long>(commit.time));
  return std::string(time) + "/" + commit.repo + "/" + commit.hash;
}

std::string IndexKey(std::string_view word, std::string_view id) {
  return std::string(kIndexPrefix) + std::string(word) + "/" + std::string(id);
}

std::string JoinFiles(const std::vector<std::string>& files) {
  std::string joined;
  for (const std::string& file : files) {
    if (!joined.empty()) joined += '\n';
    joined += file;
  }
  return joined;
}

Fields ToFields(const Commit& commit) {
  return {{"message", commit.message},
          {"time", std::to_string(commit.time)},
          {"files", JoinFiles(commit.files)}};
}

std::vector<std::string> CommitWords(const Commit& commit) {
  return FieldWords({{"message", commit.message},
                     {"files", JoinFiles(commit.files)}},
                    Commits::kMaxWords);
}

bool FromFields(const Fields& fields, Commit& commit) {
  const auto message = fields.find("message");
  const auto time = fields.find("time");
  const auto files = fields.find("files");
  if (message == fields.end() || time == fields.end() ||
      files == fields.end()) {
    return false;
  }
  commit.message = message->second;
  const std::string& digits = time->second;
  const auto [end, error] =
      std::from_chars(digits.data(), digits.data() + digits.size(), commit.time);
  if (error != std::errc() || end != digits.data() + digits.size()) {
    return false;
  }
  commit.files.clear();
  std::string_view rest = files->second;
  while (!rest.empty()) {
    const std::size_t newline = rest.find('\n');
    commit.files.emplace_back(rest.substr(0, newline));
    if (newline == std::string_view::npos) break;
    rest.remove_prefix(newline + 1);
  }
  return true;
}

}  // namespace

Status Commits::Add(const Commit& commit, bool& added) {
  added = false;
  if (Status status = CheckName(commit.repo, commit.hash); !status.ok()) {
    return status;
  }
  if (commit.time < 0 || commit.time > kMaxTime) {
    return Status::Error("commit " + commit.hash + " has a time out of range");
  }
  const auto has_newline = [](const std::string& file) {
    return file.empty() || file.find('\n') != std::string::npos;
  };
  if (std::any_of(commit.files.begin(), commit.files.end(), has_newline)) {
    return Status::Error("commit " + commit.hash +
                         " has an empty file name or one with a newline");
  }

  const std::lock_guard lock(mutex_);
  std::optional<Commit> old;
  if (Status status = Read(commit.repo, commit.hash, old); !status.ok()) {
    return status;
  }
  const std::vector<std::string> words = CommitWords(commit);
  const std::string id = IndexId(commit);
  WriteBatch batch;
  if (old) {
    // The time may have changed too, so every old entry goes.
    const std::string old_id = IndexId(*old);
    for (const std::string& word : CommitWords(*old)) {
      batch.Delete(IndexKey(word, old_id));
    }
  }
  for (const std::string& word : words) batch.Put(IndexKey(word, id), "");
  batch.Put(RecordKey(commit.repo, commit.hash), EncodeFields(ToFields(commit)));
  if (Status status = engine_.Write(batch); !status.ok()) return status;
  added = !old;
  return Status::Ok();
}

Status Commits::Read(std::string_view repo, std::string_view hash,
                     std::optional<Commit>& commit) const {
  commit.reset();
  if (Status status = CheckName(repo, hash); !status.ok()) return status;
  std::optional<std::string> value;
  if (Status status = engine_.Get(RecordKey(repo, hash), value); !status.ok()) {
    return status;
  }
  if (!value) return Status::Ok();
  Fields fields;
  Commit read{std::string(repo), std::string(hash)};
  if (!DecodeFields(*value, fields) || !FromFields(fields, read)) {
    return Status::Error("commit " + std::string(hash) + " in " +
                         std::string(repo) + " is unreadable");
  }
  commit = std::move(read);
  return Status::Ok();
}

Status Commits::Search(std::string_view query, std::string_view repo,
                       std::size_t limit, std::vector<Commit>& commits) const {
  commits.clear();
  if (!repo.empty()) {
    if (Status status = CheckRepo(repo); !status.ok()) return status;
  }
  const std::vector<std::string> words = Words(query);
  if (words.empty()) {
    return Status::Error("nothing to search for in \"" + std::string(query) +
                         "\"");
  }
  std::set<std::string> ids;
  if (Status status = FindInIndex(engine_, kIndexPrefix, words, ids);
      !status.ok()) {
    return status;
  }
  // Ids start with the time, so the last is the newest.
  for (auto it = ids.rbegin(); it != ids.rend() && commits.size() < limit;
       ++it) {
    const std::string_view id = *it;
    const std::size_t repo_start = id.find('/') + 1;
    const std::size_t hash_start = id.find('/', repo_start) + 1;
    const std::string_view id_repo =
        id.substr(repo_start, hash_start - 1 - repo_start);
    if (!repo.empty() && id_repo != repo) continue;
    std::optional<Commit> commit;
    if (Status status = Read(id_repo, id.substr(hash_start), commit);
        !status.ok()) {
      return status;
    }
    // Skip it if it was replaced since the index was read: the entry for its
    // new time, if it has one, is the one to use.
    if (commit && IndexId(*commit) == id) commits.push_back(std::move(*commit));
  }
  return Status::Ok();
}

}  // namespace lsm
