#include "engine.h"

#include <algorithm>
#include <charconv>
#include <cstdio>
#include <system_error>
#include <utility>
#include <vector>

#include "wal_record.h"
#include "files.h"

namespace lsm {
namespace {

namespace fs = std::filesystem;

Status FileError(std::string_view action, const fs::path& path,
                 const std::error_code& error) {
  return Status::Error("can't " + std::string(action) + " " + path.string() +
                       ": " + error.message());
}

fs::path LogPath(const fs::path& folder, std::uint64_t number) {
  char name[32];
  std::snprintf(name, sizeof(name), "%06llu.wal",
                static_cast<unsigned long long>(number));
  return folder / name;
}

// The number of a log file such as 000012.wal, or nothing for other files.
std::optional<std::uint64_t> LogNumber(const fs::path& path) {
  if (path.extension() != ".wal") return std::nullopt;
  const std::string stem = path.stem().string();
  std::uint64_t number = 0;
  const char* const end = stem.data() + stem.size();
  const auto [stopped, error] = std::from_chars(stem.data(), end, number);
  if (error != std::errc{} || stopped != end) return std::nullopt;
  return number;
}

Status FindLogs(const fs::path& folder, std::vector<std::uint64_t>& numbers) {
  std::error_code error;
  fs::directory_iterator it(folder, error);
  for (; !error && it != fs::directory_iterator(); it.increment(error)) {
    if (const auto number = LogNumber(it->path())) numbers.push_back(*number);
  }
  if (error) return FileError("list", folder, error);
  std::sort(numbers.begin(), numbers.end());
  return Status::Ok();
}

// Whether an undamaged record starts anywhere after the front of `log`. The
// damaged record's length can't be trusted, so this tries every position.
bool HasLaterRecord(std::string_view log) {
  std::string_view payload;
  while (!log.empty()) {
    log.remove_prefix(1);
    std::string_view rest = log;
    if (ReadWalRecord(rest, payload) == WalReadResult::kRecord) return true;
  }
  return false;
}

}  // namespace

Status Engine::Open(const fs::path& folder, const Options& options,
                    std::unique_ptr<Engine>& engine) {
  if (const std::error_code error = CreateFolder(folder)) {
    return FileError("create", folder, error);
  }
  std::unique_ptr<Engine> opened(new Engine());
  const fs::path lock_path = folder / "LOCK";
  std::error_code error = AcquireLock(lock_path, opened->lock_);
  if (error == std::errc::device_or_resource_busy) {
    return Status::Error(folder.string() + " is already open");
  }
  if (error) return FileError("lock", lock_path, error);

  std::vector<std::uint64_t> logs;
  if (Status status = FindLogs(folder, logs); !status.ok()) return status;

  std::string contents;
  std::size_t good_size = 0;
  if (!logs.empty()) {
    // The newest log always holds everything. Any older one is left over from
    // an opening that was interrupted just before deleting it.
    const fs::path path = LogPath(folder, logs.back());
    if (const std::error_code error = ReadFile(path, contents)) {
      return FileError("read", path, error);
    }
    if (Status status = opened->Replay(contents, good_size); !status.ok()) {
      return Status::Error(path.string() + " is damaged: " + status.message());
    }
  }

  // Copy the good part into a new log instead of adding to the old one. That
  // leaves any unfinished record behind, and guarantees that what was just
  // restored is on disk before anything is built on top of it. The new log
  // only gets its real name once it is complete.
  const fs::path path = LogPath(folder, logs.empty() ? 1 : logs.back() + 1);
  const fs::path unfinished = path.string() + ".tmp";
  fs::remove(unfinished, error);
  if (error) return FileError("remove", unfinished, error);
  std::unique_ptr<WritableFile> file;
  error = CreateWritableFile(unfinished, file);
  if (!error) {
    error = file->Append(std::string_view(contents).substr(0, good_size));
  }
  if (!error) error = file->Sync();
  if (!error) error = RenameFile(unfinished, path);
  if (error) return FileError("write", path, error);

  // Not being able to delete an old log is harmless: the newest one wins.
  for (const std::uint64_t number : logs) {
    fs::remove(LogPath(folder, number), error);
  }

  opened->wal_ =
      std::make_unique<WalWriter>(std::move(file), options.sync_mode);
  engine = std::move(opened);
  return Status::Ok();
}

Status Engine::Replay(std::string_view log, std::size_t& good_size) {
  const std::size_t size = log.size();
  std::string_view payload;
  std::vector<Operation> operations;
  while (true) {
    good_size = size - log.size();
    const std::string where = "at byte " + std::to_string(good_size);
    switch (ReadWalRecord(log, payload)) {
      case WalReadResult::kEnd:
      case WalReadResult::kCutOff:
        return Status::Ok();
      case WalReadResult::kDamaged:
        // A power cut can garble the last write, which was never reported as
        // saved. If a good record follows, this one had been saved.
        if (!HasLaterRecord(log)) return Status::Ok();
        return Status::Error("bad record " + where +
                             ", with good records after it");
      case WalReadResult::kRecord:
        break;
    }

    std::uint64_t first_sequence = 0;
    if (!DecodeBatch(payload, first_sequence, operations)) {
      return Status::Error("unreadable batch " + where);
    }
    const std::uint64_t expected = last_sequence_ + 1;
    if (first_sequence != expected) {
      return Status::Error("expected write " + std::to_string(expected) +
                           " but found " + std::to_string(first_sequence) +
                           " " + where);
    }
    Apply(first_sequence, operations);
  }
}

void Engine::Apply(std::uint64_t first_sequence,
                   const std::vector<Operation>& operations) {
  std::uint64_t sequence = first_sequence;
  for (const Operation& operation : operations) {
    recent_.Insert(
        {operation.key, sequence++, operation.type, operation.value});
  }
  last_sequence_.store(sequence - 1, std::memory_order_release);
}

Status Engine::Write(const WriteBatch& batch) {
  if (batch.operations().empty()) return Status::Ok();

  const std::lock_guard lock(write_mutex_);
  const std::uint64_t first_sequence = last_sequence_ + 1;
  const std::error_code error =
      wal_->Append(EncodeBatch(first_sequence, batch.operations()));
  if (error) return Status::Error("can't save: " + error.message());
  Apply(first_sequence, batch.operations());
  return Status::Ok();
}

Status Engine::Put(std::string_view key, std::string_view value) {
  WriteBatch batch;
  batch.Put(key, value);
  return Write(batch);
}

Status Engine::Delete(std::string_view key) {
  WriteBatch batch;
  batch.Delete(key);
  return Write(batch);
}

std::optional<std::string> Engine::Get(std::string_view key) const {
  const Entry* const entry =
      recent_.Find(key, last_sequence_.load(std::memory_order_acquire));
  if (entry == nullptr || entry->type == EntryType::kTombstone) {
    return std::nullopt;
  }
  return entry->value;
}

}  // namespace lsm
