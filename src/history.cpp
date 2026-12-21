#include "history.h"

#include <algorithm>
#include <charconv>
#include <cstdio>
#include <set>
#include <utility>

namespace lsm {
namespace {

constexpr std::string_view kRecordPrefix = "debug/";
constexpr std::string_view kIndexPrefix = "idx/debug/";
constexpr std::string_view kNextIdKey = "meta/next_debug_id";

std::string RecordKey(std::string_view id) {
  return std::string(kRecordPrefix) + std::string(id);
}

std::string IndexKey(std::string_view word, std::string_view id) {
  return std::string(kIndexPrefix) + std::string(word) + "/" + std::string(id);
}

std::vector<std::string> RecordWords(const Fields& fields) {
  return FieldWords(fields, History::kMaxWords);
}

// Ids must be plain, so that they can't reach into other keys.
Status CheckId(std::string_view id) {
  if (id.empty() || id.size() > 20 ||
      !std::all_of(id.begin(), id.end(),
                   [](char c) { return c >= '0' && c <= '9'; })) {
    return Status::Error("not a record id: " + std::string(id));
  }
  return Status::Ok();
}

}  // namespace

Options HistoryOptions(Options base) {
  base.keep_history_prefixes.emplace_back(kRecordPrefix);
  return base;
}

Status History::Save(std::string_view id, const std::optional<Fields>& old,
                     const Fields& fields, WriteBatch batch) {
  const std::vector<std::string> new_words = RecordWords(fields);
  const std::set<std::string> keep(new_words.begin(), new_words.end());
  if (old) {
    for (const std::string& word : RecordWords(*old)) {
      if (!keep.contains(word)) batch.Delete(IndexKey(word, id));
    }
  }
  for (const std::string& word : new_words) batch.Put(IndexKey(word, id), "");
  batch.Put(RecordKey(id), EncodeFields(fields));
  return engine_.Write(batch);
}

Status History::Create(const Fields& fields, std::string& id) {
  const std::lock_guard lock(mutex_);
  std::optional<std::string> next;
  if (Status status = engine_.Get(kNextIdKey, next); !status.ok()) {
    return status;
  }
  unsigned long long number = 1;
  if (next) {
    const auto [end, error] =
        std::from_chars(next->data(), next->data() + next->size(), number);
    if (error != std::errc() || end != next->data() + next->size()) {
      return Status::Error("unreadable next id: " + *next);
    }
  }
  char padded[24];
  std::snprintf(padded, sizeof(padded), "%08llu", number);
  WriteBatch batch;
  batch.Put(kNextIdKey, std::to_string(number + 1));
  if (Status status = Save(padded, std::nullopt, fields, std::move(batch));
      !status.ok()) {
    return status;
  }
  id = padded;
  return Status::Ok();
}

Status History::Update(std::string_view id, const Fields& fields) {
  if (Status status = CheckId(id); !status.ok()) return status;
  const std::lock_guard lock(mutex_);
  std::optional<Fields> old;
  if (Status status = Read(id, old); !status.ok()) return status;
  if (!old) return Status::Error("no record " + std::string(id));
  return Save(id, old, fields);
}

Status History::Read(std::string_view id, std::optional<Fields>& fields) const {
  fields.reset();
  if (Status status = CheckId(id); !status.ok()) return status;
  std::optional<std::string> value;
  if (Status status = engine_.Get(RecordKey(id), value); !status.ok()) {
    return status;
  }
  if (!value) return Status::Ok();
  fields.emplace();
  if (!DecodeFields(*value, *fields)) {
    fields.reset();
    return Status::Error("record " + std::string(id) + " is unreadable");
  }
  return Status::Ok();
}

Status History::Versions(std::string_view id,
                         std::vector<Version>& versions) const {
  versions.clear();
  if (Status status = CheckId(id); !status.ok()) return status;
  std::vector<Engine::Version> stored;
  if (Status status = engine_.GetVersions(RecordKey(id), stored);
      !status.ok()) {
    return status;
  }
  for (const Engine::Version& version : stored) {
    Version decoded{version.sequence, version.deleted, {}};
    if (!version.deleted && !DecodeFields(version.value, decoded.fields)) {
      return Status::Error("record " + std::string(id) + " is unreadable");
    }
    versions.push_back(std::move(decoded));
  }
  return Status::Ok();
}

Status History::Delete(std::string_view id) {
  if (Status status = CheckId(id); !status.ok()) return status;
  const std::lock_guard lock(mutex_);
  std::optional<Fields> old;
  if (Status status = Read(id, old); !status.ok()) return status;
  if (!old) return Status::Error("no record " + std::string(id));
  WriteBatch batch;
  for (const std::string& word : RecordWords(*old)) {
    batch.Delete(IndexKey(word, id));
  }
  batch.Delete(RecordKey(id));
  return engine_.Write(batch);
}

Status History::Purge(std::string_view id) {
  if (Status status = CheckId(id); !status.ok()) return status;
  const std::lock_guard lock(mutex_);
  const std::string record = RecordKey(id);
  const std::string index_end = "/" + std::string(id);
  std::uint64_t removed = 0;
  Status status = engine_.Purge(
      [&](std::string_view key) {
        return key == record ||
               (key.starts_with(kIndexPrefix) && key.ends_with(index_end));
      },
      removed);
  if (!status.ok()) return status;
  if (removed == 0) return Status::Error("no record " + std::string(id));
  return Status::Ok();
}

Status History::Restore(std::string_view id, std::uint64_t sequence) {
  if (Status status = CheckId(id); !status.ok()) return status;
  const std::lock_guard lock(mutex_);
  std::vector<Version> versions;
  if (Status status = Versions(id, versions); !status.ok()) return status;
  // Newest first, so the first one at or before `sequence` was current then.
  const auto then = std::find_if(
      versions.begin(), versions.end(),
      [&](const Version& version) { return version.sequence <= sequence; });
  if (then == versions.end() || then->deleted) {
    return Status::Error("record " + std::string(id) +
                         " didn't exist as of write " +
                         std::to_string(sequence));
  }
  std::optional<Fields> current;
  if (!versions.front().deleted) current = versions.front().fields;
  return Save(id, current, then->fields);
}

Status History::Search(std::string_view query, std::size_t limit,
                       std::vector<std::string>& ids) const {
  ids.clear();
  const std::vector<std::string> words = Words(query);
  if (words.empty()) {
    return Status::Error("nothing to search for in \"" + std::string(query) +
                         "\"");
  }
  std::set<std::string> found;
  if (Status status = FindInIndex(engine_, kIndexPrefix, words, found);
      !status.ok()) {
    return status;
  }
  for (auto it = found.rbegin(); it != found.rend() && ids.size() < limit;
       ++it) {
    ids.push_back(*it);
  }
  return Status::Ok();
}

}  // namespace lsm
