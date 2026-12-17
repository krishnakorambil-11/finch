// Files and folders. This is the one place that deals with the differences
// between Windows and Linux.
#pragma once

#include <filesystem>
#include <memory>
#include <string>
#include <string_view>
#include <system_error>

namespace lsm {

// A file that is only ever added to.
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

// Replace `contents` with the whole file.
[[nodiscard]] std::error_code ReadFile(const std::filesystem::path& path,
                                       std::string& contents);

// Rename a file within its folder, so that the new name survives a power cut.
// The file may be open. `to` must not exist.
[[nodiscard]] std::error_code RenameFile(const std::filesystem::path& from,
                                         const std::filesystem::path& to);

// Create a folder that survives a power cut, unless it already exists. Its
// parent must exist.
[[nodiscard]] std::error_code CreateFolder(const std::filesystem::path& path);

}  // namespace lsm
