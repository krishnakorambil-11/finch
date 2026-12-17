// The storage engine: a folder of files that holds keys and values.
#pragma once

#include <atomic>
#include <cstdint>
#include <filesystem>
#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <string_view>

#include "files.h"
#include "skip_list.h"
#include "status.h"
#include "wal_writer.h"
#include "write_batch.h"

namespace lsm {

struct Options {
  SyncMode sync_mode = SyncMode::kEveryWrite;
};

// Safe to use from several threads. Only one Engine can have a folder open at a
// time, in this program or any other.
class Engine {
 public:
  // Open the database in `folder`, creating the folder if it doesn't exist,
  // and restore everything that was saved.
  //
  // An unfinished write at the end of the log is normal after a crash, and is
  // dropped. Damage anywhere else means saved data was lost, so opening fails
  // and the files are left as they were. It also fails if the folder is already
  // open.
  static Status Open(const std::filesystem::path& folder,
                     const Options& options, std::unique_ptr<Engine>& engine);

  // Save every write in `batch`, or none of them. Readers never see part of
  // a batch.
  Status Write(const WriteBatch& batch);
  Status Put(std::string_view key, std::string_view value);
  Status Delete(std::string_view key);

  // The current value of `key`, or nothing if it is missing or deleted.
  std::optional<std::string> Get(std::string_view key) const;

 private:
  Engine() = default;

  // Rebuild the skip list from a log's contents. On success, `good_size` is
  // the size of the part worth keeping.
  Status Replay(std::string_view log, std::size_t& good_size);
  void Apply(std::uint64_t first_sequence,
             const std::vector<Operation>& operations);

  std::unique_ptr<FileLock> lock_;  // First, so it is released last.
  std::mutex write_mutex_;
  std::unique_ptr<WalWriter> wal_;
  SkipList recent_;
  // Readers ignore anything newer than this, which is what hides a batch
  // until all of it is in the skip list.
  std::atomic<std::uint64_t> last_sequence_{0};
};

}  // namespace lsm
