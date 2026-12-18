// Files and folders. This is the one place that deals with the differences
// between Windows and Linux.
#pragma once

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <memory>
#include <string>
#include <string_view>
#include <system_error>
#include <vector>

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

// A file that is read in pieces. Safe to use from several threads.
class RandomAccessFile {
 public:
  virtual ~RandomAccessFile() = default;

  virtual std::uint64_t Size() const = 0;

  // Replace `data` with exactly `size` bytes starting at `offset`. Reaching
  // past the end of the file is an error.
  [[nodiscard]] virtual std::error_code Read(std::uint64_t offset,
                                             std::size_t size,
                                             std::string& data) const = 0;
};

[[nodiscard]] std::error_code OpenRandomAccessFile(
    const std::filesystem::path& path, std::unique_ptr<RandomAccessFile>& file);

// Replace `contents` with the whole file.
[[nodiscard]] std::error_code ReadFile(const std::filesystem::path& path,
                                       std::string& contents);

// Rename a file within its folder, so that the new name survives a power cut.
// The file may be open. `to` must not exist.
[[nodiscard]] std::error_code RenameFile(const std::filesystem::path& from,
                                         const std::filesystem::path& to);

// Write `contents` to a new file that only appears under `path` once all of it
// is on disk, so a crash never leaves a partial file there. A leftover from an
// earlier attempt is replaced. `file` is left open for adding more.
[[nodiscard]] std::error_code CreateCompleteFile(
    const std::filesystem::path& path, std::string_view contents,
    std::unique_ptr<WritableFile>& file);

// The path of a numbered file such as 000012.wal.
std::filesystem::path NumberedFile(const std::filesystem::path& folder,
                                   std::uint64_t number,
                                   std::string_view extension);

// Replace `numbers` with those of the numbered files in `folder` that have
// `extension` (such as ".wal"), smallest first.
[[nodiscard]] std::error_code FindNumberedFiles(
    const std::filesystem::path& folder, std::string_view extension,
    std::vector<std::uint64_t>& numbers);

// Create a folder that survives a power cut, unless it already exists. Its
// parent must exist.
[[nodiscard]] std::error_code CreateFolder(const std::filesystem::path& path);

// Holds a lock until destroyed. The system also releases it if the program
// crashes, so a lock can never be left behind.
class FileLock {
 public:
  virtual ~FileLock() = default;
};

// Lock `path`, creating the file if needed. Fails with
// std::errc::device_or_resource_busy if it is already locked, by this program
// or another. The file stays after the lock is released: deleting it could let
// two programs each lock a different file with the same name.
[[nodiscard]] std::error_code AcquireLock(const std::filesystem::path& path,
                                          std::unique_ptr<FileLock>& lock);

}  // namespace lsm
