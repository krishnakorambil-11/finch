// The manifest: the record of which sorted tables make up the database.
//
// A table is only part of the database once the manifest says so. Anything
// else in the folder is left over from a crash.
//
// The manifest is a log of changes, in the same record format as the WAL, kept
// in numbered files such as 000003.manifest. Opening it writes the current
// state as a single change to the next number, then deletes the older files, so
// the newest file always holds everything. Every change is synced before it
// counts as saved, because losing one could lose tables.
//
// A change is a list of fields, each starting with a 1-byte tag:
//
//   1 log number (8) | 2 next file number (8) | 3 last sequence number (8)
//   | 4 added table: number (8), level (4), size (8), smallest key (string),
//     largest key (string)
//   | 5 removed table: number (8)
#pragma once

#include <cstdint>
#include <filesystem>
#include <map>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "status.h"
#include "wal_writer.h"

namespace lsm {

struct TableInfo {
  std::uint64_t number = 0;
  std::uint32_t level = 0;
  std::uint64_t size = 0;  // In bytes.
  std::string smallest_key;
  std::string largest_key;

  bool operator==(const TableInfo&) const = default;
};

struct ManifestState {
  // Logs numbered below this are already in tables, and can be deleted.
  std::uint64_t log_number = 0;
  // The number for the next new table or log, so none is ever reused.
  std::uint64_t next_file_number = 1;
  // The newest sequence number in any table. Once the logs are deleted,
  // nothing else remembers it.
  std::uint64_t last_sequence = 0;
  std::map<std::uint64_t, TableInfo> tables;  // By number.

  bool operator==(const ManifestState&) const = default;
};

// One change. Fields left empty stay as they were.
struct ManifestEdit {
  std::optional<std::uint64_t> log_number;
  std::optional<std::uint64_t> next_file_number;
  std::optional<std::uint64_t> last_sequence;
  std::vector<TableInfo> added;
  std::vector<std::uint64_t> removed;  // Removed before adding.
};

std::string EncodeManifestEdit(const ManifestEdit& edit);
[[nodiscard]] bool DecodeManifestEdit(std::string_view input,
                                      ManifestEdit& edit);

// Apply `edit` to `state`, or change nothing and fail if it doesn't make
// sense: removing a table that isn't there, adding one that is, or a number
// going backwards.
Status ApplyManifestEdit(const ManifestEdit& edit, ManifestState& state);

// Not safe to use from several threads.
class Manifest {
 public:
  // Open the manifest in `folder`, or start an empty one if there is none.
  //
  // As with the WAL, an unfinished change at the end is dropped. Damage
  // anywhere else fails, and the files are left as they were.
  static Status Open(const std::filesystem::path& folder,
                     std::unique_ptr<Manifest>& manifest);

  const ManifestState& state() const { return state_; }

  // Save `edit`, and only then apply it to state(). On failure state() is
  // unchanged. After a failed write every later call fails, as with the WAL,
  // and the edit may still be there after a restart.
  Status Save(const ManifestEdit& edit);

 private:
  Manifest() = default;

  ManifestState state_;
  std::unique_ptr<WalWriter> log_;
};

}  // namespace lsm
