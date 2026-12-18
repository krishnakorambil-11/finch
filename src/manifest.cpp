#include "manifest.h"

#include <string_view>
#include <system_error>
#include <utility>

#include "coding.h"
#include "files.h"
#include "wal_record.h"

namespace lsm {
namespace {

namespace fs = std::filesystem;

constexpr std::string_view kManifestExtension = ".manifest";

enum Tag : std::uint8_t {
  kLogNumber = 1,
  kNextFileNumber = 2,
  kLastSequence = 3,
  kAddedTable = 4,
  kRemovedTable = 5,
};

void PutNumber(std::string& dst, Tag tag,
               const std::optional<std::uint64_t>& number) {
  if (!number) return;
  dst.push_back(static_cast<char>(tag));
  PutFixed64(dst, *number);
}

Status SetNumber(std::string_view name,
                 const std::optional<std::uint64_t>& number,
                 std::uint64_t& field) {
  if (!number) return Status::Ok();
  if (*number < field) {
    return Status::Error(std::string(name) + " would go back from " +
                         std::to_string(field) + " to " +
                         std::to_string(*number));
  }
  field = *number;
  return Status::Ok();
}

Status FileError(std::string_view action, const fs::path& path,
                 const std::error_code& error) {
  return Status::Error("can't " + std::string(action) + " " + path.string() +
                       ": " + error.message());
}

// Rebuild the state from a manifest's contents.
Status Replay(std::string_view log, ManifestState& state) {
  const std::size_t size = log.size();
  std::string_view payload;
  ManifestEdit edit;
  while (true) {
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
    if (!DecodeManifestEdit(payload, edit)) {
      return Status::Error("unreadable change " + where);
    }
    if (Status status = ApplyManifestEdit(edit, state); !status.ok()) {
      return Status::Error("impossible change " + where + ": " +
                           status.message());
    }
  }
}

}  // namespace

std::string EncodeManifestEdit(const ManifestEdit& edit) {
  std::string dst;
  PutNumber(dst, kLogNumber, edit.log_number);
  PutNumber(dst, kNextFileNumber, edit.next_file_number);
  PutNumber(dst, kLastSequence, edit.last_sequence);
  for (const std::uint64_t number : edit.removed) {
    PutNumber(dst, kRemovedTable, number);
  }
  for (const TableInfo& table : edit.added) {
    dst.push_back(static_cast<char>(kAddedTable));
    PutFixed64(dst, table.number);
    PutFixed32(dst, table.level);
    PutFixed64(dst, table.size);
    PutString(dst, table.smallest_key);
    PutString(dst, table.largest_key);
  }
  return dst;
}

bool DecodeManifestEdit(std::string_view input, ManifestEdit& edit) {
  edit = {};
  while (!input.empty()) {
    const auto tag = static_cast<std::uint8_t>(input.front());
    input.remove_prefix(1);
    std::uint64_t number = 0;
    switch (tag) {
      case kLogNumber:
      case kNextFileNumber:
      case kLastSequence:
      case kRemovedTable:
        if (!GetFixed64(input, number)) return false;
        if (tag == kLogNumber) edit.log_number = number;
        if (tag == kNextFileNumber) edit.next_file_number = number;
        if (tag == kLastSequence) edit.last_sequence = number;
        if (tag == kRemovedTable) edit.removed.push_back(number);
        break;
      case kAddedTable: {
        TableInfo table;
        std::string_view smallest;
        std::string_view largest;
        if (!GetFixed64(input, table.number) ||
            !GetFixed32(input, table.level) ||
            !GetFixed64(input, table.size) || !GetString(input, smallest) ||
            !GetString(input, largest)) {
          return false;
        }
        table.smallest_key = smallest;
        table.largest_key = largest;
        edit.added.push_back(std::move(table));
        break;
      }
      default:
        return false;
    }
  }
  return true;
}

Status ApplyManifestEdit(const ManifestEdit& edit, ManifestState& state) {
  // Work on a copy, so a bad edit changes nothing.
  ManifestState changed = state;
  Status status = SetNumber("log number", edit.log_number, changed.log_number);
  if (status.ok()) {
    status = SetNumber("next file number", edit.next_file_number,
                       changed.next_file_number);
  }
  if (status.ok()) {
    status = SetNumber("last sequence number", edit.last_sequence,
                       changed.last_sequence);
  }
  if (!status.ok()) return status;

  for (const std::uint64_t number : edit.removed) {
    if (changed.tables.erase(number) == 0) {
      return Status::Error("table " + std::to_string(number) +
                           " is removed but isn't there");
    }
  }
  for (const TableInfo& table : edit.added) {
    const std::string name = "table " + std::to_string(table.number);
    if (table.number >= changed.next_file_number) {
      return Status::Error(name + " has a number that wasn't handed out yet");
    }
    if (table.largest_key < table.smallest_key) {
      return Status::Error(name + " has its smallest key after its largest");
    }
    if (!changed.tables.emplace(table.number, table).second) {
      return Status::Error(name + " is added but is already there");
    }
  }
  state = std::move(changed);
  return Status::Ok();
}

Status Manifest::Open(const fs::path& folder,
                      std::unique_ptr<Manifest>& manifest) {
  std::vector<std::uint64_t> numbers;
  std::error_code error =
      FindNumberedFiles(folder, kManifestExtension, numbers);
  if (error) return FileError("list", folder, error);

  std::unique_ptr<Manifest> opened(new Manifest());
  if (!numbers.empty()) {
    // The newest file always holds everything. Any older one is left over
    // from an opening that was interrupted just before deleting it.
    const fs::path path =
        NumberedFile(folder, numbers.back(), kManifestExtension);
    std::string contents;
    if ((error = ReadFile(path, contents))) {
      return FileError("read", path, error);
    }
    if (Status status = Replay(contents, opened->state_); !status.ok()) {
      return Status::Error(path.string() + " is damaged: " + status.message());
    }
  }

  // Start a new file holding the whole state as one change. Like a new log,
  // it only gets its real name once it is complete and on disk.
  const ManifestState& state = opened->state_;
  ManifestEdit everything;
  everything.log_number = state.log_number;
  everything.next_file_number = state.next_file_number;
  everything.last_sequence = state.last_sequence;
  for (const auto& [number, table] : state.tables) {
    everything.added.push_back(table);
  }
  std::string contents;
  if (!AppendWalRecord(contents, EncodeManifestEdit(everything))) {
    return Status::Error("the manifest is too large to save");
  }
  const fs::path path = NumberedFile(
      folder, numbers.empty() ? 1 : numbers.back() + 1, kManifestExtension);
  std::unique_ptr<WritableFile> file;
  if ((error = CreateCompleteFile(path, contents, file))) {
    return FileError("write", path, error);
  }

  // Not being able to delete an old file is harmless: the newest one wins.
  for (const std::uint64_t number : numbers) {
    fs::remove(NumberedFile(folder, number, kManifestExtension), error);
  }

  opened->log_ =
      std::make_unique<WalWriter>(std::move(file), SyncMode::kEveryWrite);
  manifest = std::move(opened);
  return Status::Ok();
}

Status Manifest::Save(const ManifestEdit& edit) {
  ManifestState changed = state_;
  if (Status status = ApplyManifestEdit(edit, changed); !status.ok()) {
    return status;
  }
  if (const std::error_code error = log_->Append(EncodeManifestEdit(edit))) {
    return Status::Error("can't save to the manifest: " + error.message());
  }
  state_ = std::move(changed);
  return Status::Ok();
}

}  // namespace lsm
