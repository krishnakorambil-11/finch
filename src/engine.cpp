#include "engine.h"

#include <algorithm>
#include <string>
#include <string_view>
#include <system_error>
#include <utility>
#include <vector>

#include "files.h"
#include "wal_record.h"

namespace lsm {
namespace {

namespace fs = std::filesystem;

constexpr std::string_view kLogExtension = ".wal";
constexpr std::string_view kTableExtension = ".sst";
constexpr std::string_view kManifestExtension = ".manifest";

// Roughly what the skip list uses for each entry beyond its key and value.
constexpr std::size_t kEntryOverhead = 64;

Status FileError(std::string_view action, const fs::path& path,
                 const std::error_code& error) {
  return Status::Error("can't " + std::string(action) + " " + path.string() +
                       ": " + error.message());
}

Status OpenTable(const fs::path& path, std::shared_ptr<const Table>& table) {
  std::unique_ptr<RandomAccessFile> file;
  if (const std::error_code error = OpenRandomAccessFile(path, file)) {
    return FileError("open", path, error);
  }
  std::unique_ptr<Table> opened;
  if (Status status = Table::Open(std::move(file), opened); !status.ok()) {
    return Status::Error(path.string() + " is damaged: " + status.message());
  }
  table = std::move(opened);
  return Status::Ok();
}

}  // namespace

// Files in the folder:
//
//   LOCK            held while the database is open
//   NNNNNN.manifest which tables are in use, and which logs are still needed
//   NNNNNN.sst      sorted tables
//   NNNNNN.wal      logs of writes not yet in a table
//
// Tables and logs share one sequence of numbers, so a higher number is always
// newer.
Status Engine::Open(const fs::path& folder, const Options& options,
                    std::unique_ptr<Engine>& engine) {
  if (const std::error_code error = CreateFolder(folder)) {
    return FileError("create", folder, error);
  }
  std::unique_ptr<Engine> opened(new Engine(folder, options));
  const fs::path lock_path = folder / "LOCK";
  std::error_code error = AcquireLock(lock_path, opened->lock_);
  if (error == std::errc::device_or_resource_busy) {
    return Status::Error(folder.string() + " is already open");
  }
  if (error) return FileError("lock", lock_path, error);

  std::vector<std::uint64_t> manifests;
  std::vector<std::uint64_t> tables;
  std::vector<std::uint64_t> logs;
  error = FindNumberedFiles(folder, kManifestExtension, manifests);
  if (!error) error = FindNumberedFiles(folder, kTableExtension, tables);
  if (!error) error = FindNumberedFiles(folder, kLogExtension, logs);
  if (error) return FileError("list", folder, error);

  // A manifest is made the first time a database opens, before any table
  // exists. Without it there is no telling which tables are in use, and
  // starting a new one would throw them all away.
  if (manifests.empty() && !tables.empty()) {
    return Status::Error(folder.string() +
                         " has tables but no manifest listing them");
  }
  if (Status status = Manifest::Open(folder, opened->manifest_); !status.ok()) {
    return status;
  }
  const ManifestState& saved = opened->manifest_->state();

  // A table that isn't listed is left over from a flush that crashed before
  // it was saved in the manifest. Its writes are still in the logs.
  for (const std::uint64_t number : tables) {
    if (!saved.tables.contains(number)) {
      fs::remove(NumberedFile(folder, number, kTableExtension), error);
    }
  }
  auto state = std::make_shared<ReadState>();
  opened->active_ = std::make_shared<SkipList>();
  state->recent = opened->active_;
  for (auto it = saved.tables.rbegin(); it != saved.tables.rend(); ++it) {
    const TableInfo& info = it->second;
    TableRef ref{info, nullptr};
    const fs::path path = NumberedFile(folder, info.number, kTableExtension);
    if (Status status = OpenTable(path, ref.table); !status.ok()) {
      return status;
    }
    state->tables.push_back(std::move(ref));
  }
  opened->state_ = state;
  opened->last_sequence_ = saved.last_sequence;

  // Logs below the manifest's log number are already in tables, and are left
  // over from a flush that crashed before deleting them. The rest are replayed
  // oldest first. Copies of a batch can be in more than one log after a crash,
  // so a batch that is already saved is skipped.
  std::string kept;
  for (const std::uint64_t number : logs) {
    if (number < saved.log_number) continue;
    const fs::path path = NumberedFile(folder, number, kLogExtension);
    std::string contents;
    if (const std::error_code error = ReadFile(path, contents)) {
      return FileError("read", path, error);
    }
    if (Status status = opened->Replay(contents, kept); !status.ok()) {
      return Status::Error(path.string() + " is damaged: " + status.message());
    }
  }

  // Copy what was kept into a new log instead of adding to an old one. That
  // leaves any unfinished record behind, and guarantees that what was just
  // restored is on disk before anything is built on top of it. The new number
  // is above every file in the folder, so it can't clash with a leftover.
  std::uint64_t next = saved.next_file_number;
  if (!tables.empty()) next = std::max(next, tables.back() + 1);
  if (!logs.empty()) next = std::max(next, logs.back() + 1);
  const std::uint64_t log_number = next++;
  const fs::path path = NumberedFile(folder, log_number, kLogExtension);
  std::unique_ptr<WritableFile> file;
  if ((error = CreateCompleteFile(path, kept, file))) {
    return FileError("write", path, error);
  }
  ManifestEdit edit;
  edit.log_number = log_number;
  edit.next_file_number = next;
  if (Status status = opened->manifest_->Save(edit); !status.ok()) {
    return status;
  }

  // Not being able to delete an old log is harmless: it is skipped next time.
  for (const std::uint64_t number : logs) {
    fs::remove(NumberedFile(folder, number, kLogExtension), error);
  }

  opened->wal_ =
      std::make_unique<WalWriter>(std::move(file), options.sync_mode);
  opened->log_number_ = log_number;
  opened->next_file_number_ = next;
  Engine* const raw = opened.get();
  opened->flusher_ = std::thread([raw] { raw->FlushInBackground(); });
  engine = std::move(opened);
  return Status::Ok();
}

Engine::~Engine() {
  if (!flusher_.joinable()) return;
  {
    const std::lock_guard lock(flush_mutex_);
    closing_ = true;
  }
  flush_changed_.notify_all();
  flusher_.join();
}

Status Engine::Replay(std::string_view log, std::string& kept) {
  const std::size_t size = log.size();
  std::string_view payload;
  std::vector<Operation> operations;
  while (true) {
    const std::string_view record = log;
    const std::string where = "at byte " + std::to_string(size - log.size());
    switch (ReadWalRecord(log, payload)) {
      case WalReadResult::kEnd:
      case WalReadResult::kCutOff:
        return Status::Ok();
      case WalReadResult::kDamaged:
        if (!HasLaterWalRecord(log)) return Status::Ok();
        return Status::Error("bad record " + where +
                             ", with good records after it");
      case WalReadResult::kRecord:
        break;
    }

    std::uint64_t first_sequence = 0;
    if (!DecodeBatch(payload, first_sequence, operations) ||
        operations.empty()) {
      return Status::Error("unreadable batch " + where);
    }
    const std::uint64_t last = first_sequence + operations.size() - 1;
    if (last <= last_sequence_) continue;  // Already saved.
    const std::uint64_t expected = last_sequence_ + 1;
    if (first_sequence != expected) {
      return Status::Error("expected write " + std::to_string(expected) +
                           " but found " + std::to_string(first_sequence) +
                           " " + where);
    }
    Apply(first_sequence, operations);
    kept.append(record.substr(0, record.size() - log.size()));
  }
}

void Engine::Apply(std::uint64_t first_sequence,
                   const std::vector<Operation>& operations) {
  std::uint64_t sequence = first_sequence;
  for (const Operation& operation : operations) {
    skip_list_bytes_ +=
        operation.key.size() + operation.value.size() + kEntryOverhead;
    active_->Insert(
        {operation.key, sequence++, operation.type, operation.value});
  }
  last_sequence_.store(sequence - 1, std::memory_order_release);
}

// A flush is split between the writer and the flushing thread. The steps are
// ordered so that a crash between any two loses nothing:
//
//   Writer, in SwitchSkipList:
//   1. Create the next log.              Not in the manifest yet, but the
//                                        next opening replays every log
//                                        from the manifest's log number on.
//   2. Switch writes to the new log and an empty skip list. The full one
//      still answers reads.
//
//   Flushing thread, in Flush:
//   3. Write the table and sync it.     A crash leaves an unlisted table,
//                                        which the next opening deletes.
//   4. Save the change to the manifest.  The table now counts, and the old
//                                        log is no longer needed.
//   5. Reads move from the full skip list to the table.
//   6. Delete the old log.               A crash before this leaves a log
//                                        the next opening skips and deletes.
Status Engine::SwitchSkipList() {
  std::unique_lock lock(flush_mutex_);
  // Both skip lists are full: wait for the older one to be saved.
  flush_changed_.wait(lock, [this] {
    return flushing_ == nullptr || !background_error_.ok();
  });
  if (!background_error_.ok()) {
    return Status::Error("an earlier flush failed: " +
                         background_error_.message());
  }

  const std::uint64_t log_number = next_file_number_++;
  const fs::path log_path = NumberedFile(folder_, log_number, kLogExtension);
  std::unique_ptr<WritableFile> log_file;
  if (const std::error_code error = CreateWritableFile(log_path, log_file)) {
    return FileError("create", log_path, error);
  }

  flushing_ = active_;
  flushing_log_ = log_number_;
  flushing_sequence_ = last_sequence_;
  log_number_ = log_number;
  wal_ = std::make_unique<WalWriter>(std::move(log_file), options_.sync_mode);
  active_ = std::make_shared<SkipList>();
  skip_list_bytes_ = 0;

  auto state = std::make_shared<ReadState>(*state_);
  state->recent = active_;
  state->flushing = flushing_;
  Publish(std::move(state));
  flush_changed_.notify_all();
  return Status::Ok();
}

void Engine::FlushInBackground() {
  std::unique_lock lock(flush_mutex_);
  while (true) {
    flush_changed_.wait(lock, [this] {
      return closing_ || (flushing_ != nullptr && background_error_.ok());
    });
    // Closing waits for a pending flush, so its log can be deleted.
    if (flushing_ == nullptr || !background_error_.ok()) return;

    const std::uint64_t table_number = next_file_number_++;
    const std::shared_ptr<const SkipList> list = flushing_;
    lock.unlock();
    TableRef ref;
    Status status = WriteTable(*list, table_number, ref);
    lock.lock();

    if (status.ok()) {
      ManifestEdit edit;
      edit.added.push_back(ref.info);
      edit.next_file_number = next_file_number_;
      edit.log_number = log_number_;
      // Not last_sequence_: newer writes are only in the active log, and
      // the next opening must not skip them.
      edit.last_sequence = flushing_sequence_;
      status = manifest_->Save(edit);
    }
    if (!status.ok()) {
      // The skip list still answers reads, and its log still holds it.
      background_error_ = status;
      flush_changed_.notify_all();
      continue;
    }

    auto state = std::make_shared<ReadState>(*state_);
    state->flushing = nullptr;
    state->tables.insert(state->tables.begin(), std::move(ref));
    Publish(std::move(state));
    flushing_ = nullptr;
    // Not being able to delete it is harmless: the next opening skips it.
    std::error_code ignored;
    fs::remove(NumberedFile(folder_, flushing_log_, kLogExtension), ignored);
    flush_changed_.notify_all();
  }
}

Status Engine::WriteTable(const SkipList& list, std::uint64_t number,
                          TableRef& ref) {
  const fs::path path = NumberedFile(folder_, number, kTableExtension);
  TableInfo info{number, 0, 0, "", ""};
  std::unique_ptr<WritableFile> file;
  std::error_code error = CreateWritableFile(path, file);
  if (error) return FileError("create", path, error);
  TableBuilder builder(*file);
  SkipList::Iterator it(list);
  bool first = true;
  for (it.SeekToFirst(); it.Valid(); it.Next()) {
    if (first) info.smallest_key = it.entry().key;
    first = false;
    info.largest_key = it.entry().key;
    if (Status status = builder.Add(it.entry()); !status.ok()) return status;
  }
  if (Status status = builder.Finish(); !status.ok()) return status;
  file.reset();

  if (Status status = OpenTable(path, ref.table); !status.ok()) return status;
  info.size = fs::file_size(path, error);
  if (error) return FileError("measure", path, error);
  ref.info = std::move(info);
  return Status::Ok();
}

void Engine::Publish(std::shared_ptr<ReadState> state) {
  const std::lock_guard lock(state_mutex_);
  state_ = std::move(state);
}

Status Engine::Write(const WriteBatch& batch) {
  if (batch.operations().empty()) return Status::Ok();

  const std::lock_guard lock(write_mutex_);
  if (skip_list_bytes_ >= options_.skip_list_size) {
    if (Status status = SwitchSkipList(); !status.ok()) {
      return Status::Error("can't save: " + status.message());
    }
  }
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

Status Engine::Get(std::string_view key,
                   std::optional<std::string>& value) const {
  value.reset();
  // The sequence number first: whatever state is picked up after it holds
  // every write up to it.
  const std::uint64_t sequence = last_sequence_.load(std::memory_order_acquire);
  std::shared_ptr<const ReadState> state;
  {
    const std::lock_guard lock(state_mutex_);
    state = state_;
  }

  std::optional<Entry> found;
  for (const SkipList* list : {state->recent.get(), state->flushing.get()}) {
    if (found || list == nullptr) continue;
    if (const Entry* const entry = list->Find(key, sequence)) found = *entry;
  }
  for (const TableRef& ref : state->tables) {
    if (found) break;
    if (key < ref.info.smallest_key || key > ref.info.largest_key) continue;
    if (Status status = ref.table->Find(key, sequence, found); !status.ok()) {
      return Status::Error("can't read table " +
                           std::to_string(ref.info.number) + ": " +
                           status.message());
    }
  }
  if (found && found->type == EntryType::kValue) {
    value = std::move(found->value);
  }
  return Status::Ok();
}

}  // namespace lsm
