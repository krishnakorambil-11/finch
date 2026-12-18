// The storage engine: a folder of files that holds keys and values.
#pragma once

#include <atomic>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "files.h"
#include "manifest.h"
#include "skip_list.h"
#include "status.h"
#include "table.h"
#include "wal_writer.h"
#include "write_batch.h"

namespace lsm {

struct Options {
  SyncMode sync_mode = SyncMode::kEveryWrite;
  // Once the skip list holds about this many bytes, the next write first saves
  // it to a sorted table. Larger means fewer tables, but more memory and a
  // longer log to replay after a crash.
  std::size_t skip_list_size = 4 * 1024 * 1024;
};

// Safe to use from several threads. Only one Engine can have a folder open at a
// time, in this program or any other.
class Engine {
 public:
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
  Status Write(const WriteBatch& batch);
  Status Put(std::string_view key, std::string_view value);
  Status Delete(std::string_view key);

  // Set `value` to the current value of `key`, or nothing if it is missing or
  // deleted. A damaged table is an error, never "missing".
  Status Get(std::string_view key, std::optional<std::string>& value) const;

 private:
  struct TableRef {
    TableInfo info;
    std::shared_ptr<const Table> table;
  };
  // Everything a read looks at. Replaced as a whole when a flush finishes,
  // so a reader that holds one is never affected by the change.
  struct ReadState {
    std::shared_ptr<SkipList> recent;
    std::vector<TableRef> tables;  // Newest first.
  };

  Engine(const std::filesystem::path& folder, const Options& options)
      : folder_(folder), options_(options) {}

  // Add the batches in a log's contents that aren't already saved. Records
  // worth keeping are copied to `kept`.
  Status Replay(std::string_view log, std::string& kept);
  void Apply(std::uint64_t first_sequence,
             const std::vector<Operation>& operations);
  // Save the skip list to a new table, and start a new, empty one with its
  // own log.
  Status Flush();

  std::unique_ptr<FileLock> lock_;  // First, so it is released last.
  const std::filesystem::path folder_;
  const Options options_;

  // Used only by the writer, which holds write_mutex_.
  std::mutex write_mutex_;
  std::unique_ptr<Manifest> manifest_;
  std::unique_ptr<WalWriter> wal_;
  std::uint64_t log_number_ = 0;
  std::uint64_t next_file_number_ = 1;
  std::size_t skip_list_bytes_ = 0;

  // Changed only by the writer, and read by readers under state_mutex_.
  mutable std::mutex state_mutex_;
  std::shared_ptr<ReadState> state_;

  // Readers ignore anything newer than this, which is what hides a batch
  // until all of it is in the skip list.
  std::atomic<std::uint64_t> last_sequence_{0};
};

}  // namespace lsm
