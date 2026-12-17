// A file that is only ever added to. This is the one place that deals with the
// differences between Windows and Linux when writing.
#pragma once

#include <filesystem>
#include <memory>
#include <string_view>
#include <system_error>

namespace lsm {

class WritableFile {
 public:
  virtual ~WritableFile() = default;

  // Add `data` to the end of the file. On failure, part of it may have been
  // written.
  [[nodiscard]] virtual std::error_code Append(std::string_view data) = 0;

  // Return only once everything appended so far is on the disk.
  [[nodiscard]] virtual std::error_code Sync() = 0;
};

// Create a new, empty file. Fails if `path` already exists. On success the
// file itself, not just its contents, will survive a power cut.
[[nodiscard]] std::error_code CreateWritableFile(
    const std::filesystem::path& path, std::unique_ptr<WritableFile>& file);

}  // namespace lsm
