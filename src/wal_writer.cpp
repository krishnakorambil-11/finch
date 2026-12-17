#include "wal_writer.h"

#include <utility>

#include "wal_record.h"

namespace lsm {

WalWriter::WalWriter(std::unique_ptr<WritableFile> file, SyncMode sync_mode)
    : file_(std::move(file)), sync_mode_(sync_mode) {}

std::error_code WalWriter::Append(std::string_view payload) {
  if (failure_) return failure_;

  buffer_.clear();
  if (!AppendWalRecord(buffer_, payload)) {
    // Nothing was written, so the log is still usable.
    return std::make_error_code(std::errc::message_size);
  }

  failure_ = file_->Append(buffer_);
  if (!failure_ && sync_mode_ == SyncMode::kEveryWrite) {
    failure_ = file_->Sync();
  }
  return failure_;
}

}  // namespace lsm
