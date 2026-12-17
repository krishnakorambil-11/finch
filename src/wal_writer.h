// Writes records to a write-ahead log file.
#pragma once

#include <memory>
#include <string>
#include <string_view>
#include <system_error>

#include "writable_file.h"

namespace lsm {

enum class SyncMode {
  kEveryWrite,  // A saved record survives a power cut.
  kNever,       // Faster. Survives the engine crashing, but a power cut can
                // lose recent records.
};

class WalWriter {
 public:
  WalWriter(std::unique_ptr<WritableFile> file, SyncMode sync_mode);

  // Save `payload` as one record. Success means it is saved, as defined by the
  // sync mode.
  //
  // After a failed write or sync, the end of the file can't be trusted, so
  // every later call fails with the same error. Trying the sync again isn't
  // safe: the system may have already thrown away the data it couldn't write,
  // and would then report success.
  //
  // A failed record may still be there after a restart.
  [[nodiscard]] std::error_code Append(std::string_view payload);

 private:
  std::unique_ptr<WritableFile> file_;
  SyncMode sync_mode_;
  std::error_code failure_;
  std::string buffer_;
};

}  // namespace lsm
