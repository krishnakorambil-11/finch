#include "engine.h"

#include <algorithm>
#include <functional>
#include <optional>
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

// Read order: level 0 newest first (its tables can overlap, and newer ones
// win), then each deeper level by key (its tables never overlap).
void SortTables(std::vector<Engine::TableRef>& tables) {
  std::sort(tables.begin(), tables.end(),
            [](const Engine::TableRef& a, const Engine::TableRef& b) {
              if (a.info.level != b.info.level) {
                return a.info.level < b.info.level;
              }
              if (a.info.level == 0) return a.info.number > b.info.number;
              return a.info.smallest_key < b.info.smallest_key;
            });
}

bool Covers(const TableInfo& table, std::string_view key) {
  return table.smallest_key <= key && key <= table.largest_key;
}

class SkipListSource final : public EntryIterator {
 public:
  explicit SkipListSource(const SkipList& list) : it_(list) {}
  void SeekToFirst() override { it_.SeekToFirst(); }
  void Seek(std::string_view key) override { it_.Seek(key); }
  void Next() override { it_.Next(); }
  bool Valid() const override { return it_.Valid(); }
  const Entry& entry() const override { return it_.entry(); }
  Status status() const override { return Status::Ok(); }

 private:
  SkipList::Iterator it_;
};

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

  // A table that isn't listed is left over from a crash: either a flush or
  // merge that hadn't saved it in the manifest yet, or a merge that had
  // replaced it but not deleted it. Either way its contents are elsewhere.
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
  SortTables(state->tables);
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
    if ((error = ReadFile(path, contents))) {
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

// Flushing comes first, since writes may be waiting for it. Merging runs when
// there is nothing to flush, and closing doesn't wait for it.
void Engine::FlushInBackground() {
  std::unique_lock lock(flush_mutex_);
  while (true) {
    flush_changed_.wait(lock, [this] {
      return closing_ ||
             (background_error_.ok() &&
              (flushing_ != nullptr || (!purging_ && NeedsMerge())));
    });
    if (!background_error_.ok()) return;
    Status status = Status::Ok();
    if (flushing_ != nullptr) {
      status = Flush(lock);
    } else if (!closing_ && !purging_ && NeedsMerge()) {
      merging_ = true;
      status = Merge(lock);
      merging_ = false;
    } else {
      return;
    }
    // Nothing is lost: what failed to be saved is still where it was. But
    // retrying would most likely fail the same way.
    if (!status.ok()) background_error_ = status;
    flush_changed_.notify_all();
  }
}

Status Engine::Flush(std::unique_lock<std::mutex>& lock) {
  const std::shared_ptr<const SkipList> list = flushing_;
  lock.unlock();
  SkipListSource source(*list);
  std::vector<TableRef> tables;
  Status status = WriteTables(
      source, 0, 0, [](const Entry&) { return true; }, tables);
  lock.lock();
  if (!status.ok()) return status;

  ManifestEdit edit;
  for (const TableRef& ref : tables) edit.added.push_back(ref.info);
  edit.next_file_number = next_file_number_;
  edit.log_number = log_number_;
  // Not last_sequence_: newer writes are only in the active log, and the next
  // opening must not skip them.
  edit.last_sequence = flushing_sequence_;
  if (status = manifest_->Save(edit); !status.ok()) {
    RemoveTables(tables);
    return status;
  }

  auto state = std::make_shared<ReadState>(*state_);
  state->flushing = nullptr;
  state->tables.insert(state->tables.end(), tables.begin(), tables.end());
  SortTables(state->tables);
  Publish(std::move(state));
  flushing_ = nullptr;
  // Not being able to delete it is harmless: the next opening skips it.
  std::error_code ignored;
  fs::remove(NumberedFile(folder_, flushing_log_, kLogExtension), ignored);
  return Status::Ok();
}

std::uint64_t Engine::LevelLimit(std::uint32_t level) const {
  std::uint64_t limit = options_.level1_bytes;
  for (std::uint32_t i = 1; i < level; ++i) {
    limit *= options_.level_size_multiplier;
  }
  return limit;
}

bool Engine::KeepsHistory(std::string_view key) const {
  return std::any_of(options_.keep_history_prefixes.begin(),
                     options_.keep_history_prefixes.end(),
                     [&](const std::string& prefix) {
                       return key.starts_with(prefix);
                     });
}

bool Engine::NeedsMerge() const {
  std::uint32_t level = 0;
  std::vector<TableInfo> inputs;
  std::vector<TableInfo> deeper;
  return PickMerge(level, inputs, deeper);
}

// Level 0 first, since every read checks all of it. Then the first level over
// its size limit, merging one of its tables down. Each level takes its tables
// in turn, by key, so the whole level gets merged down over time instead of
// the same part again and again.
bool Engine::PickMerge(std::uint32_t& level, std::vector<TableInfo>& inputs,
                       std::vector<TableInfo>& deeper) const {
  const auto& tables = manifest_->state().tables;
  std::vector<std::vector<TableInfo>> levels(kLevels);
  for (const auto& [number, table] : tables) {
    levels[std::min<std::uint32_t>(table.level, kLevels - 1)].push_back(table);
  }

  inputs.clear();
  if (levels[0].size() >= options_.level0_tables) {
    level = 0;
    inputs = levels[0];
  } else {
    for (level = 1; level + 1 < kLevels; ++level) {
      std::uint64_t bytes = 0;
      for (const TableInfo& table : levels[level]) bytes += table.size;
      if (bytes <= LevelLimit(level)) continue;
      std::sort(levels[level].begin(), levels[level].end(),
                [](const TableInfo& a, const TableInfo& b) {
                  return a.smallest_key < b.smallest_key;
                });
      const std::string& after = merge_pointer_[level];
      auto next = std::find_if(
          levels[level].begin(), levels[level].end(),
          [&](const TableInfo& table) { return table.smallest_key > after; });
      if (next == levels[level].end()) next = levels[level].begin();
      inputs.push_back(*next);
      break;
    }
    if (inputs.empty()) return false;
  }

  // The range of keys being merged, and the tables in the next level that
  // overlap it: they are merged in, so that level never has two tables
  // sharing a key.
  std::string smallest = inputs.front().smallest_key;
  std::string largest = inputs.front().largest_key;
  for (const TableInfo& input : inputs) {
    smallest = std::min(smallest, input.smallest_key);
    largest = std::max(largest, input.largest_key);
  }
  for (const TableInfo& table : levels[level + 1]) {
    if (table.smallest_key <= largest && smallest <= table.largest_key) {
      inputs.push_back(table);
    }
  }
  deeper.clear();
  for (std::uint32_t i = level + 2; i < kLevels; ++i) {
    deeper.insert(deeper.end(), levels[i].begin(), levels[i].end());
  }
  return true;
}

// Merges tables from one level, and the tables in the next level their keys
// overlap, into new tables in the next level. Only the newest version of each
// key is kept, unless its prefix keeps history. A tombstone is dropped too
// when no deeper level could hold an older version of its key: until then it
// is what hides that version.
//
// The order is the same as for a flush: write and sync the new tables, then
// swap them for the old ones in the manifest in a single change, then delete
// the old ones. A crash before the swap leaves unlisted new tables; a crash
// after it leaves unlisted old ones. The next opening deletes either.
Status Engine::Merge(std::unique_lock<std::mutex>& lock) {
  std::uint32_t level = 0;
  std::vector<TableInfo> inputs;
  std::vector<TableInfo> deeper;
  if (!PickMerge(level, inputs, deeper)) return Status::Ok();
  // The tables stay open while they are read, even if nothing else uses them.
  std::vector<std::shared_ptr<const Table>> open;
  std::vector<std::unique_ptr<EntryIterator>> sources;
  for (const TableInfo& input : inputs) {
    for (const TableRef& ref : state_->tables) {
      if (ref.info.number != input.number) continue;
      open.push_back(ref.table);
      sources.push_back(ref.table->NewIterator());
    }
  }
  lock.unlock();

  const std::unique_ptr<EntryIterator> merged =
      NewMergingIterator(std::move(sources));
  bool has_previous = false;
  std::string previous;
  const auto keep = [&](const Entry& entry) {
    const bool history = KeepsHistory(entry.key);
    // Entries come newest first, so a repeated key is an older version.
    if (has_previous && entry.key == previous) return history;
    has_previous = true;
    previous = entry.key;
    if (entry.type != EntryType::kTombstone || history) return true;
    return std::any_of(deeper.begin(), deeper.end(), [&](const TableInfo& t) {
      return Covers(t, entry.key);
    });
  };
  std::vector<TableRef> outputs;
  Status status =
      WriteTables(*merged, level + 1, options_.table_size, keep, outputs);
  lock.lock();
  if (!status.ok()) return status;

  if (level > 0) merge_pointer_[level] = inputs.front().largest_key;
  ManifestEdit edit;
  for (const TableInfo& input : inputs) edit.removed.push_back(input.number);
  for (const TableRef& output : outputs) edit.added.push_back(output.info);
  edit.next_file_number = next_file_number_;
  if (status = manifest_->Save(edit); !status.ok()) {
    RemoveTables(outputs);
    return status;
  }

  auto state = std::make_shared<ReadState>(*state_);
  std::erase_if(state->tables, [&](const TableRef& ref) {
    return std::any_of(inputs.begin(), inputs.end(), [&](const TableInfo& t) {
      return t.number == ref.info.number;
    });
  });
  state->tables.insert(state->tables.end(), outputs.begin(), outputs.end());
  SortTables(state->tables);
  Publish(std::move(state));
  // Readers that still hold the old tables keep their files open. Not being
  // able to delete one is harmless: the next opening deletes it.
  for (const TableInfo& input : inputs) {
    std::error_code ignored;
    fs::remove(NumberedFile(folder_, input.number, kTableExtension), ignored);
  }
  return Status::Ok();
}

Status Engine::WriteTables(EntryIterator& source, std::uint32_t level,
                           std::uint64_t max_size,
                           const std::function<bool(const Entry&)>& keep,
                           std::vector<TableRef>& tables) {
  tables.clear();
  std::vector<fs::path> created;
  std::unique_ptr<WritableFile> file;
  std::optional<TableBuilder> builder;
  TableInfo info;
  fs::path path;

  const auto finish = [&]() -> Status {
    if (Status status = builder->Finish(); !status.ok()) return status;
    builder.reset();
    file.reset();
    TableRef ref{info, nullptr};
    if (Status status = OpenTable(path, ref.table); !status.ok()) {
      return status;
    }
    std::error_code error;
    ref.info.size = fs::file_size(path, error);
    if (error) return FileError("measure", path, error);
    tables.push_back(std::move(ref));
    return Status::Ok();
  };

  Status status = Status::Ok();
  for (source.SeekToFirst(); status.ok() && source.Valid(); source.Next()) {
    const Entry& entry = source.entry();
    if (!keep(entry)) continue;
    // Versions of a key stay in one table, so tables never share a key.
    if (builder && max_size != 0 && builder->FileSize() >= max_size &&
        entry.key != info.largest_key) {
      status = finish();
      if (!status.ok()) break;
    }
    if (!builder) {
      std::uint64_t number = 0;
      {
        const std::lock_guard lock(flush_mutex_);
        number = next_file_number_++;
      }
      path = NumberedFile(folder_, number, kTableExtension);
      if (const std::error_code error = CreateWritableFile(path, file)) {
        status = FileError("create", path, error);
        break;
      }
      created.push_back(path);
      builder.emplace(*file);
      info = TableInfo{number, level, 0, entry.key, entry.key};
    }
    info.largest_key = entry.key;
    status = builder->Add(entry);
  }
  if (status.ok()) status = source.status();
  if (status.ok() && builder) status = finish();
  if (!status.ok()) {
    builder.reset();
    file.reset();
    tables.clear();
    for (const fs::path& unused : created) {
      std::error_code ignored;
      fs::remove(unused, ignored);
    }
  }
  return status;
}

void Engine::RemoveTables(const std::vector<TableRef>& tables) {
  for (const TableRef& ref : tables) {
    std::error_code ignored;
    fs::remove(NumberedFile(folder_, ref.info.number, kTableExtension),
               ignored);
  }
}

// Purging rewrites every file that could hold a removed key, in the same
// safe order as a merge:
//
//   1. Level 0 and the skip list are merged into one new table, and each
//      deeper table holding a removed key is rewritten without it. Level 0
//      can't be rewritten table by table: its tables overlap, and a new
//      number would make an old table look newer than the rest.
//   2. A new, empty log takes over from the one holding the skip list.
//   3. One manifest edit swaps the tables and the log, and then the manifest
//      is rewritten from scratch, since its old edits name keys too.
//   4. The old tables and logs are deleted.
//
// A crash before step 3 leaves the old files in use and the new ones
// unlisted, so the next opening deletes the new ones. After it, the old ones
// are unlisted and go instead.
Status Engine::Purge(const std::function<bool(std::string_view key)>& remove,
                     std::uint64_t& removed) {
  removed = 0;
  const std::lock_guard write_lock(write_mutex_);
  std::unique_lock lock(flush_mutex_);
  purging_ = true;
  const auto finish = [&](Status status) {
    if (!lock.owns_lock()) lock.lock();
    purging_ = false;
    flush_changed_.notify_all();
    return status;
  };
  flush_changed_.wait(lock, [this] {
    return (flushing_ == nullptr && !merging_) || !background_error_.ok();
  });
  if (!background_error_.ok()) {
    return finish(Status::Error("an earlier flush failed: " +
                                background_error_.message()));
  }
  // Nothing else changes the state now: writes wait for write_mutex_, and
  // the flushing thread has nothing to flush and may not merge.
  std::shared_ptr<const ReadState> state = state_;
  lock.unlock();

  const auto keep = [&](const Entry& entry) {
    if (!remove(entry.key)) return true;
    ++removed;
    return false;
  };
  std::vector<TableRef> replaced;
  std::vector<std::unique_ptr<EntryIterator>> level0;
  level0.push_back(std::make_unique<SkipListSource>(*state->recent));
  std::vector<TableRef> deeper;
  for (const TableRef& ref : state->tables) {
    if (ref.info.level == 0) {
      level0.push_back(ref.table->NewIterator());
      replaced.push_back(ref);
      continue;
    }
    const std::unique_ptr<EntryIterator> it = ref.table->NewIterator();
    for (it->SeekToFirst(); it->Valid(); it->Next()) {
      if (remove(it->entry().key)) break;
    }
    if (!it->status().ok()) {
      return finish(Status::Error("can't read table " +
                                  std::to_string(ref.info.number) + ": " +
                                  it->status().message()));
    }
    if (it->Valid()) deeper.push_back(ref);
  }

  std::vector<TableRef> added;
  const std::unique_ptr<EntryIterator> merged =
      NewMergingIterator(std::move(level0));
  Status status = WriteTables(*merged, 0, 0, keep, added);
  for (const TableRef& ref : deeper) {
    if (!status.ok()) break;
    const std::unique_ptr<EntryIterator> it = ref.table->NewIterator();
    std::vector<TableRef> made;
    status = WriteTables(*it, ref.info.level, 0, keep, made);
    added.insert(added.end(), made.begin(), made.end());
    replaced.push_back(ref);
  }
  if (!status.ok()) {
    RemoveTables(added);
    return finish(status);
  }

  lock.lock();
  const std::uint64_t log_number = next_file_number_++;
  const fs::path log_path = NumberedFile(folder_, log_number, kLogExtension);
  std::unique_ptr<WritableFile> log_file;
  if (const std::error_code error = CreateCompleteFile(log_path, "", log_file)) {
    RemoveTables(added);
    return finish(FileError("create", log_path, error));
  }
  ManifestEdit edit;
  for (const TableRef& ref : replaced) edit.removed.push_back(ref.info.number);
  for (const TableRef& ref : added) edit.added.push_back(ref.info);
  edit.log_number = log_number;
  edit.next_file_number = next_file_number_;
  edit.last_sequence = last_sequence_.load();
  if (status = manifest_->Save(edit); !status.ok()) {
    RemoveTables(added);
    log_file.reset();
    std::error_code ignored;
    fs::remove(log_path, ignored);
    return finish(status);
  }

  // The new files are in use from here on.
  auto next = std::make_shared<ReadState>();
  active_ = std::make_shared<SkipList>();
  skip_list_bytes_ = 0;
  next->recent = active_;
  for (const TableRef& ref : state->tables) {
    if (std::none_of(replaced.begin(), replaced.end(),
                     [&](const TableRef& old) {
                       return old.info.number == ref.info.number;
                     })) {
      next->tables.push_back(ref);
    }
  }
  next->tables.insert(next->tables.end(), added.begin(), added.end());
  SortTables(next->tables);
  Publish(std::move(next));
  wal_ = std::make_unique<WalWriter>(std::move(log_file), options_.sync_mode);
  log_number_ = log_number;

  // Close the old tables, so deleting them takes their names at once.
  state.reset();
  for (TableRef& ref : replaced) ref.table.reset();
  manifest_.reset();
  if (status = Manifest::Open(folder_, manifest_); !status.ok()) {
    background_error_ = status;
    return finish(Status::Error("purged, but the old manifest remains: " +
                                status.message()));
  }

  // Every other log, every unlisted table, and any unfinished file. Not
  // being able to delete one is an error here: it may hold a removed key.
  std::vector<std::uint64_t> logs;
  std::vector<std::uint64_t> tables;
  std::error_code error = FindNumberedFiles(folder_, kLogExtension, logs);
  if (!error) error = FindNumberedFiles(folder_, kTableExtension, tables);
  if (error) return finish(FileError("list", folder_, error));
  std::vector<fs::path> leftovers;
  for (const std::uint64_t number : logs) {
    if (number != log_number_) {
      leftovers.push_back(NumberedFile(folder_, number, kLogExtension));
    }
  }
  for (const std::uint64_t number : tables) {
    if (!manifest_->state().tables.contains(number)) {
      leftovers.push_back(NumberedFile(folder_, number, kTableExtension));
    }
  }
  for (const fs::directory_entry& file : fs::directory_iterator(folder_, error)) {
    if (file.path().extension() == ".tmp") leftovers.push_back(file.path());
  }
  if (error) return finish(FileError("list", folder_, error));
  for (const fs::path& path : leftovers) {
    if (fs::remove(path, error); error) {
      return finish(FileError("delete", path, error));
    }
  }
  return finish(Status::Ok());
}

std::vector<LevelStats> Engine::Stats() const {
  std::shared_ptr<const ReadState> state;
  {
    const std::lock_guard lock(state_mutex_);
    state = state_;
  }
  std::vector<LevelStats> levels;
  for (const TableRef& ref : state->tables) {
    if (levels.size() <= ref.info.level) levels.resize(ref.info.level + 1);
    ++levels[ref.info.level].tables;
    levels[ref.info.level].bytes += ref.info.size;
  }
  return levels;
}

Engine::SkipListStats Engine::SkipListUsage() const {
  std::shared_ptr<const ReadState> state;
  {
    const std::lock_guard lock(state_mutex_);
    state = state_;
  }
  return {skip_list_bytes_.load(std::memory_order_relaxed),
          options_.skip_list_size, state->flushing != nullptr};
}

Engine::FilterStats Engine::FilterUsage() const {
  return {filter_checks_.load(std::memory_order_relaxed),
          filter_said_no_.load(std::memory_order_relaxed),
          filter_false_positives_.load(std::memory_order_relaxed)};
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

std::shared_ptr<const Engine::ReadState> Engine::Snapshot(
    std::uint64_t& sequence) const {
  // The state first, then the sequence number. Merging drops old versions, so
  // a newer state may have lost the version that was current at an older
  // sequence number. The other way round is safe: anything newer than this
  // state is simply not seen, as if the read had happened a moment earlier.
  std::shared_ptr<const ReadState> state;
  {
    const std::lock_guard lock(state_mutex_);
    state = state_;
  }
  sequence = last_sequence_.load(std::memory_order_acquire);
  return state;
}

Status Engine::Get(std::string_view key, std::optional<std::string>& value,
                   std::uint64_t as_of) const {
  value.reset();
  std::optional<Entry> found;
  if (Status status = Find(key, as_of, found, nullptr); !status.ok()) {
    return status;
  }
  if (found && found->type == EntryType::kValue) {
    value = std::move(found->value);
  }
  return Status::Ok();
}

Status Engine::Explain(std::string_view key,
                       ReadExplanation& explanation) const {
  explanation = {};
  std::optional<Entry> found;
  if (Status status = Find(key, kLatest, found, &explanation); !status.ok()) {
    return status;
  }
  if (found) {
    const bool deleted = found->type == EntryType::kTombstone;
    explanation.found = Version{found->sequence, deleted,
                                deleted ? std::string() : found->value};
  }
  return Status::Ok();
}

Status Engine::Find(std::string_view key, std::uint64_t as_of,
                    std::optional<Entry>& found,
                    ReadExplanation* explanation) const {
  using Source = ReadStep::Source;
  using Result = ReadStep::Result;
  found.reset();
  std::uint64_t sequence = 0;
  const std::shared_ptr<const ReadState> state = Snapshot(sequence);
  sequence = std::min(sequence, as_of);
  if (explanation) explanation->sequence = sequence;
  auto step = [&](Source source, Result result, const TableInfo* info) {
    if (!explanation) return;
    explanation->steps.push_back(
        {source, result, info ? info->number : 0, info ? info->level : 0});
  };

  // Newest sources first. The first version at or before `sequence` wins.
  const std::pair<const SkipList*, Source> lists[] = {
      {state->recent.get(), Source::kSkipList},
      {state->flushing.get(), Source::kFlushingSkipList}};
  for (const auto& [list, source] : lists) {
    if (found || list == nullptr) continue;
    if (const Entry* const entry = list->Find(key, sequence)) found = *entry;
    step(source, found ? Result::kFound : Result::kNotHere, nullptr);
  }
  for (const TableRef& ref : state->tables) {
    if (found) {
      if (explanation) ++explanation->tables_unread;
      continue;
    }
    if (!Covers(ref.info, key)) {
      step(Source::kTable, Result::kOutsideRange, &ref.info);
      continue;
    }
    // Find checks the filter too; asking first tells the two apart.
    const bool counted = as_of == kLatest;
    if (counted) filter_checks_.fetch_add(1, std::memory_order_relaxed);
    if (!ref.table->MayHave(key)) {
      if (counted) filter_said_no_.fetch_add(1, std::memory_order_relaxed);
      step(Source::kTable, Result::kFilterSaidNo, &ref.info);
      continue;
    }
    if (Status status = ref.table->Find(key, sequence, found); !status.ok()) {
      return Status::Error("can't read table " +
                           std::to_string(ref.info.number) + ": " +
                           status.message());
    }
    // Reading the past, the key may be here with only newer versions: that
    // is no fault of the filter, so only reads of the newest are counted.
    if (!found && counted) {
      filter_false_positives_.fetch_add(1, std::memory_order_relaxed);
    }
    step(Source::kTable, found ? Result::kFound : Result::kNotHere, &ref.info);
  }
  return Status::Ok();
}

Status Engine::Scan(
    std::string_view prefix,
    const std::function<bool(std::string_view, std::string_view)>& visit)
    const {
  std::uint64_t sequence = 0;
  const std::shared_ptr<const ReadState> state = Snapshot(sequence);

  std::vector<std::unique_ptr<EntryIterator>> sources;
  for (const SkipList* list : {state->recent.get(), state->flushing.get()}) {
    if (list != nullptr) sources.push_back(std::make_unique<SkipListSource>(*list));
  }
  for (const TableRef& ref : state->tables) {
    // Skip tables that end before the prefix, or start after every key that
    // has it.
    if (ref.info.largest_key < prefix) continue;
    if (ref.info.smallest_key > prefix &&
        !std::string_view(ref.info.smallest_key).starts_with(prefix)) {
      continue;
    }
    // Or whose bloom filter rules the prefix out.
    if (prefix.ends_with('/') && !ref.table->MayHavePrefix(prefix)) continue;
    sources.push_back(ref.table->NewIterator());
  }
  const std::unique_ptr<EntryIterator> merged =
      NewMergingIterator(std::move(sources));

  bool has_previous = false;
  std::string previous;
  for (merged->Seek(prefix); merged->Valid(); merged->Next()) {
    const Entry& entry = merged->entry();
    if (!std::string_view(entry.key).starts_with(prefix)) break;
    // Part of a batch that isn't finished yet.
    if (entry.sequence > sequence) continue;
    // Versions come newest first, so a repeated key is an older version.
    if (has_previous && entry.key == previous) continue;
    has_previous = true;
    previous = entry.key;
    if (entry.type == EntryType::kTombstone) continue;
    if (!visit(entry.key, entry.value)) return Status::Ok();
  }
  if (Status status = merged->status(); !status.ok()) {
    return Status::Error("can't read table: " + status.message());
  }
  return Status::Ok();
}

Status Engine::GetVersions(std::string_view key,
                           std::vector<Version>& versions) const {
  versions.clear();
  std::uint64_t sequence = 0;
  const std::shared_ptr<const ReadState> state = Snapshot(sequence);

  std::vector<Entry> found;
  for (const SkipList* list : {state->recent.get(), state->flushing.get()}) {
    if (list == nullptr) continue;
    SkipList::Iterator it(*list);
    for (it.Seek(key); it.Valid() && it.entry().key == key; it.Next()) {
      found.push_back(it.entry());
    }
  }
  for (const TableRef& ref : state->tables) {
    if (!Covers(ref.info, key)) continue;
    if (Status status = ref.table->FindVersions(key, found); !status.ok()) {
      return Status::Error("can't read table " +
                           std::to_string(ref.info.number) + ": " +
                           status.message());
    }
  }
  std::sort(found.begin(), found.end(), [](const Entry& a, const Entry& b) {
    return a.sequence > b.sequence;
  });
  for (Entry& entry : found) {
    // Part of a batch that isn't finished yet.
    if (entry.sequence > sequence) continue;
    versions.push_back({entry.sequence, entry.type == EntryType::kTombstone,
                        std::move(entry.value)});
  }
  return Status::Ok();
}

}  // namespace lsm
