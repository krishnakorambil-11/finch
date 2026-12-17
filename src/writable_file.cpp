#include "writable_file.h"

#include <algorithm>
#include <cstddef>
#include <utility>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <fcntl.h>
#include <unistd.h>

#include <cerrno>
#endif

namespace lsm {
namespace {

// Larger writes are split, because each system limits the size of one write.
constexpr std::size_t kMaxWriteSize = std::size_t{1} << 30;

#ifdef _WIN32

std::error_code LastError() {
  return {static_cast<int>(GetLastError()), std::system_category()};
}

class WindowsFile final : public WritableFile {
 public:
  explicit WindowsFile(HANDLE handle) : handle_(handle) {}
  ~WindowsFile() override { CloseHandle(handle_); }
  WindowsFile(const WindowsFile&) = delete;
  WindowsFile& operator=(const WindowsFile&) = delete;

  std::error_code Append(std::string_view data) override {
    while (!data.empty()) {
      const auto size = static_cast<DWORD>(std::min(data.size(), kMaxWriteSize));
      DWORD written = 0;
      if (!WriteFile(handle_, data.data(), size, &written, nullptr)) {
        return LastError();
      }
      if (written == 0) return std::make_error_code(std::errc::io_error);
      data.remove_prefix(written);
    }
    return {};
  }

  std::error_code Sync() override {
    return FlushFileBuffers(handle_) ? std::error_code{} : LastError();
  }

 private:
  HANDLE handle_;
};

#else

std::error_code LastError() { return {errno, std::generic_category()}; }

class PosixFile final : public WritableFile {
 public:
  explicit PosixFile(int fd) : fd_(fd) {}
  ~PosixFile() override { close(fd_); }
  PosixFile(const PosixFile&) = delete;
  PosixFile& operator=(const PosixFile&) = delete;

  std::error_code Append(std::string_view data) override {
    while (!data.empty()) {
      const ssize_t written =
          write(fd_, data.data(), std::min(data.size(), kMaxWriteSize));
      if (written < 0) {
        if (errno == EINTR) continue;
        return LastError();
      }
      if (written == 0) return std::make_error_code(std::errc::io_error);
      data.remove_prefix(static_cast<std::size_t>(written));
    }
    return {};
  }

  std::error_code Sync() override {
    return fsync(fd_) == 0 ? std::error_code{} : LastError();
  }

 private:
  int fd_;
};

// On Linux a new file's name is stored in its folder, which needs its own
// fsync. Without it, a power cut could lose the whole file.
std::error_code SyncFolder(const std::filesystem::path& folder) {
  const int fd = open(folder.empty() ? "." : folder.c_str(),
                      O_RDONLY | O_DIRECTORY | O_CLOEXEC);
  if (fd < 0) return LastError();
  std::error_code error;
  if (fsync(fd) != 0) error = LastError();
  close(fd);
  return error;
}

#endif

}  // namespace

std::error_code CreateWritableFile(const std::filesystem::path& path,
                                   std::unique_ptr<WritableFile>& file) {
#ifdef _WIN32
  // Windows has no folder sync. NTFS keeps its own journal of new files.
  const HANDLE handle =
      CreateFileW(path.c_str(), GENERIC_WRITE, FILE_SHARE_READ, nullptr,
                  CREATE_NEW, FILE_ATTRIBUTE_NORMAL, nullptr);
  if (handle == INVALID_HANDLE_VALUE) return LastError();
  file = std::make_unique<WindowsFile>(handle);
#else
  const int fd =
      open(path.c_str(), O_WRONLY | O_CREAT | O_EXCL | O_APPEND | O_CLOEXEC,
           0600);
  if (fd < 0) return LastError();
  auto created = std::make_unique<PosixFile>(fd);
  if (const std::error_code error = SyncFolder(path.parent_path())) {
    return error;
  }
  file = std::move(created);
#endif
  return {};
}

}  // namespace lsm
