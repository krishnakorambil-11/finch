// The storage engine: a folder of files that holds keys and values.
#pragma once

#include <atomic>
#include <condition_variable>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <functional>
#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <string_view>
#include <thread>
#include <vector>

#include "files.h"
#include "iterator.h"
#include "manifest.h"
#include "skip_list.h"
#include "status.h"
#include "table.h"
#include "wal_writer.h"
#include "write_batch.h"

namespace lsm {

struct Options {
  SyncMode sync_mode = SyncMode::kEveryWrite;
  // Once the skip list holds about this many bytes, it is saved to a sorted
  // table in the background while a new one takes writes. Larger means fewer
  // tables, but more memory (up to twice this) and a longer log to replay
  // after a crash.
  std::size_t skip_list_size = 4 * 1024 * 1024;
  // Level 0 is merged into level 1 once it holds this many tables. Each read
  // may have to check every level 0 table.
  std::size_t level0_tables = 4;
  // Merging cuts what it writes into tables of about this size.
  std::uint64_t table_size = 2 * 1024 * 1024;
  // A level below 0 is merged down, a table at a time, once it holds more than
  // this many bytes: level1_bytes for level 1, and level_size_multiplier
  // times as much for each level after.
  std::uint64_t level1_bytes = 10 * 1024 * 1024;
  std::uint64_t level_size_multiplier = 10;
  // Keys starting with one of these keep every version, deletes included:
  // merging never drops them. Every other key keeps only its newest version.
  // The engine gives no meaning to the prefixes themselves.
  std::vector<std::string> keep_history_prefixes = {};
};

struct LevelStats {
  std::size_t tables = 0;
  std::uint64_t bytes = 0;
};

// Safe to use from several threads. Only one Engine can have a folder open at a
// time, in this program or any other.
class Engine {
 public:
  // Levels 0 to 6. The last one is never merged further down.
  static constexpr std::uint32_t kLevels = 7;

  // Waits for a flush in progress to finish.
  ~Engine();

  // Open the database in `folder`, creating the folder if it doesn't exist,
  // and restore everything that was saved.
  //
  // An unfinished write at the end of a log is normal after a crash, and is
  // dropped. Damage anywhere else means saved data was lost, so opening fails
  // and the saved data is left as it was. It also fails if the folder is
  // already open.
  static Status Open(const std::filesystem::path& folder,
                     const Options& options, std::unique_ptr<Engine>& engine);

  // Save every write in `batch`, or none of them. Readers never see part of
  // a batch.
  //
  // Usually doesn't wait for flushing. It does when the skip list is full and
  // the previous one is still being saved. If saving it failed, every write
  // that needs a new skip list fails too.
  Status Write(const WriteBatch& batch);
  Status Put(std::string_view key, std::string_view value);
  Status Delete(std::string_view key);

  // Every write has a sequence number, one higher than the write before.
  static constexpr std::uint64_t kLatest = UINT64_MAX;

  // Set `value` to the value of `key` as of sequence number `as_of` (by
  // default, now), or nothing if it was missing or deleted then. A damaged
  // table is an error, never "missing".
  //
  // Reading the past is exact only for keys that keep history (see
  // Options). For others, merging may have dropped the version that was
  // current then, and the key reads as missing.
  Status Get(std::string_view key, std::optional<std::string>& value,
             std::uint64_t as_of = kLatest) const;

  struct Version {
    std::uint64_t sequence;
    bool deleted;
    std::string value;  // Empty if deleted.
  };
  // Every version of `key` still stored, newest first. Under a history prefix
  // that is every version ever written; otherwise often just the newest.
  Status GetVersions(std::string_view key, std::vector<Version>& versions) const;

  // One place a read looked for its key.
  struct ReadStep {
    enum class Source { kSkipList, kFlushingSkipList, kTable };
    enum class Result {
      kFound,         // The key's newest version was here.
      kNotHere,       // Searched, and the key wasn't there. For a table, its
                      // bloom filter said it might be: a false positive.
      kOutsideRange,  // A table skipped: the key is before its smallest key
                      // or after its largest.
      kFilterSaidNo,  // A table skipped: its bloom filter ruled the key out.
    };
    Source source;
    Result result;
    std::uint64_t table = 0;  // For a table: its file number and level.
    std::uint32_t level = 0;
  };
  struct ReadExplanation {
    std::uint64_t sequence = 0;     // The read saw writes up to this one.
    std::optional<Version> found;   // The version read, if any.
    std::vector<ReadStep> steps;    // In the order they were taken.
    std::size_t tables_unread = 0;  // Tables left once the key was found.
  };
  // Read `key` as Get does, and say where it looked and why it skipped what
  // it skipped.
  Status Explain(std::string_view key, ReadExplanation& explanation) const;

  // Call `visit` with the current key and value of every key starting with
  // `prefix`, in order, skipping deleted ones, until it returns false. Sees
  // the database as it was at the start.
  Status Scan(
      std::string_view prefix,
      const std::function<bool(std::string_view key, std::string_view value)>&
          visit) const;

  // Remove every version of every key that `remove` accepts, deletes
  // included, from every file: tables, logs, and the manifest. Unlike Delete,
  // nothing is left to read or restore. `removed` is set to how many entries
  // went. Writes wait while it runs, and it is meant to run with nothing else
  // using the engine.
  Status Purge(const std::function<bool(std::string_view key)>& remove,
               std::uint64_t& removed);

  // The sequence number of the newest write.
  std::uint64_t LastSequence() const {
    return last_sequence_.load(std::memory_order_acquire);
  }

  // The tables at each level, from level 0 down.
  std::vector<LevelStats> Stats() const;

  struct SkipListStats {
    std::size_t bytes = 0;  // About how much the skip list taking writes holds.
    std::size_t limit = 0;  // Once it reaches this, it is flushed.
    bool flushing = false;  // Whether the previous one is still being saved.
  };
  SkipListStats SkipListUsage() const;

  // What tables' bloom filters did for reads of the newest values (Get and
  // Explain without `as_of`) since the engine opened.
  struct FilterStats {
    std::uint64_t checks = 0;           // Tables whose filter was asked.
    std::uint64_t said_no = 0;          // Skipped, because it said no.
    std::uint64_t false_positives = 0;  // Read for nothing: it said maybe.
  };
  FilterStats FilterUsage() const;

  struct TableRef {
    TableInfo info;
    std::shared_ptr<const Table> table;
  };

 private:
  struct ReadState;
  // The read state, then the sequence number. The definition says why.
  std::shared_ptr<const ReadState> Snapshot(std::uint64_t& sequence) const;
  // The newest version of `key` at or before `as_of`, which may be a
  // tombstone. Get and Explain share it, so an explanation is of the real
  // read. `explanation`, if given, gets the steps and the sequence.
  Status Find(std::string_view key, std::uint64_t as_of,
              std::optional<Entry>& found,
              ReadExplanation* explanation) const;

  // Everything a read looks at. Replaced as a whole when it changes, so a
  // reader that holds one is never affected.
  struct ReadState {
    std::shared_ptr<const SkipList> recent;
    std::shared_ptr<const SkipList> flushing;  // Null when not flushing.
    std::vector<TableRef> tables;              // Newest first.
  };

  Engine(const std::filesystem::path& folder, const Options& options)
      : folder_(folder), options_(options) {}

  // Add the batches in a log's contents that aren't already saved. Records
  // worth keeping are copied to `kept`.
  Status Replay(std::string_view log, std::string& kept);
  void Apply(std::uint64_t first_sequence,
             const std::vector<Operation>& operations);
  // Hand the full skip list to the flushing thread, and start a new one with
  // its own log.
  Status SwitchSkipList();
  void FlushInBackground();
  // Called with flush_mutex_ held through `lock`, which they release while
  // writing.
  Status Flush(std::unique_lock<std::mutex>& lock);
  Status Merge(std::unique_lock<std::mutex>& lock);
  bool NeedsMerge() const;
  // Choose the next merge: tables from `level`, and those they overlap in
  // the next level. `deeper` is every table below that.
  bool PickMerge(std::uint32_t& level, std::vector<TableInfo>& inputs,
                 std::vector<TableInfo>& deeper) const;
  std::uint64_t LevelLimit(std::uint32_t level) const;
  bool KeepsHistory(std::string_view key) const;
  // Write the entries of `source` that `keep` accepts to new tables at
  // `level`, starting another once one reaches `max_size` (0 for no limit).
  // On failure, any tables it made are deleted.
  Status WriteTables(EntryIterator& source, std::uint32_t level,
                     std::uint64_t max_size,
                     const std::function<bool(const Entry&)>& keep,
                     std::vector<TableRef>& tables);
  void RemoveTables(const std::vector<TableRef>& tables);
  // Replace the read state. Called only with flush_mutex_ held, which is what
  // keeps the writer and the flushing thread from replacing it at once.
  void Publish(std::shared_ptr<ReadState> state);

  std::unique_ptr<FileLock> lock_;  // First, so it is released last.
  const std::filesystem::path folder_;
  const Options options_;

  // Used only by the writer, which holds write_mutex_.
  std::mutex write_mutex_;
  std::unique_ptr<WalWriter> wal_;
  std::shared_ptr<SkipList> active_;
  // Changed only by the writer; read by anyone, for SkipListUsage.
  std::atomic<std::size_t> skip_list_bytes_{0};

  // Shared by the writer and the flushing thread.
  std::mutex flush_mutex_;
  std::condition_variable flush_changed_;
  std::unique_ptr<Manifest> manifest_;
  std::uint64_t next_file_number_ = 1;
  std::uint64_t log_number_ = 0;  // The log of the active skip list.
  // The skip list being flushed, the log that holds it, and the newest
  // sequence number in it. Set until the flush is finished.
  std::shared_ptr<const SkipList> flushing_;
  std::uint64_t flushing_log_ = 0;
  std::uint64_t flushing_sequence_ = 0;
  Status background_error_ = Status::Ok();
  bool closing_ = false;
  bool merging_ = false;
  bool purging_ = false;  // No merge starts while set.
  // Where each level's next merge starts: after this key.
  std::string merge_pointer_[kLevels];
  std::thread flusher_;

  // Readers take a copy under state_mutex_. Replaced only with flush_mutex_
  // held too, so holding that is enough to read it.
  mutable std::mutex state_mutex_;
  std::shared_ptr<const ReadState> state_;

  // Readers ignore anything newer than this, which is what hides a batch
  // until all of it is in the skip list.
  std::atomic<std::uint64_t> last_sequence_{0};

  // For FilterUsage. Counted, not guarded: they may be a read apart.
  mutable std::atomic<std::uint64_t> filter_checks_{0};
  mutable std::atomic<std::uint64_t> filter_said_no_{0};
  mutable std::atomic<std::uint64_t> filter_false_positives_{0};
};

}  // namespace lsm
