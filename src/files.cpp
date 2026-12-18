#include "files.h"

#include <algorithm>
#include <charconv>
#include <cstddef>
#include <cstdio>
#include <fstream>
#include <string>
#include <utility>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <fcntl.h>
#include <sys/file.h>
#include <unistd.h>

#include <cerrno>
#include <cstdio>
#endif

namespace lsm {
namespace {

// Larger reads and writes are split, because each system limits their size.
constexpr std::size_t kMaxIoSize = std::size_t{1} << 30;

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
      const auto size = static_cast<DWORD>(std::min(data.size(), kMaxIoSize));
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

class WindowsReader final : public RandomAccessFile {
 public:
  WindowsReader(HANDLE handle, std::uint64_t size)
      : handle_(handle), size_(size) {}
  ~WindowsReader() override { CloseHandle(handle_); }
  WindowsReader(const WindowsReader&) = delete;
  WindowsReader& operator=(const WindowsReader&) = delete;

  std::uint64_t Size() const override { return size_; }

  std::error_code Read(std::uint64_t offset, std::size_t size,
                       std::string& data) const override {
    data.resize(size);
    std::size_t done = 0;
    while (done < size) {
      OVERLAPPED position{};
      position.Offset = static_cast<DWORD>(offset + done);
      position.OffsetHigh = static_cast<DWORD>((offset + done) >> 32);
      const auto wanted =
          static_cast<DWORD>(std::min(size - done, kMaxIoSize));
      DWORD count = 0;
      if (!::ReadFile(handle_, data.data() + done, wanted, &count,
                      &position)) {
        return LastError();
      }
      if (count == 0) return std::make_error_code(std::errc::io_error);
      done += count;
    }
    return {};
  }

 private:
  HANDLE handle_;
  std::uint64_t size_;
};

class WindowsLock final : public FileLock {
 public:
  explicit WindowsLock(HANDLE handle) : handle_(handle) {}
  ~WindowsLock() override { CloseHandle(handle_); }
  WindowsLock(const WindowsLock&) = delete;
  WindowsLock& operator=(const WindowsLock&) = delete;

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
          write(fd_, data.data(), std::min(data.size(), kMaxIoSize));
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

class PosixReader final : public RandomAccessFile {
 public:
  PosixReader(int fd, std::uint64_t size) : fd_(fd), size_(size) {}
  ~PosixReader() override { close(fd_); }
  PosixReader(const PosixReader&) = delete;
  PosixReader& operator=(const PosixReader&) = delete;

  std::uint64_t Size() const override { return size_; }

  std::error_code Read(std::uint64_t offset, std::size_t size,
                       std::string& data) const override {
    data.resize(size);
    std::size_t done = 0;
    while (done < size) {
      const ssize_t count =
          pread(fd_, data.data() + done, std::min(size - done, kMaxIoSize),
                static_cast<off_t>(offset + done));
      if (count < 0) {
        if (errno == EINTR) continue;
        return LastError();
      }
      if (count == 0) return std::make_error_code(std::errc::io_error);
      done += static_cast<std::size_t>(count);
    }
    return {};
  }

 private:
  int fd_;
  std::uint64_t size_;
};

class PosixLock final : public FileLock {
 public:
  explicit PosixLock(int fd) : fd_(fd) {}
  ~PosixLock() override { close(fd_); }
  PosixLock(const PosixLock&) = delete;
  PosixLock& operator=(const PosixLock&) = delete;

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
  // FILE_SHARE_DELETE is what allows renaming the file while it is open.
  const HANDLE handle =
      CreateFileW(path.c_str(), GENERIC_WRITE,
                  FILE_SHARE_READ | FILE_SHARE_DELETE, nullptr, CREATE_NEW,
                  FILE_ATTRIBUTE_NORMAL, nullptr);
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

std::error_code OpenRandomAccessFile(const std::filesystem::path& path,
                                     std::unique_ptr<RandomAccessFile>& file) {
  std::error_code error;
  const std::uint64_t size = std::filesystem::file_size(path, error);
  if (error) return error;
#ifdef _WIN32
  const HANDLE handle =
      CreateFileW(path.c_str(), GENERIC_READ,
                  FILE_SHARE_READ | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING,
                  FILE_ATTRIBUTE_NORMAL, nullptr);
  if (handle == INVALID_HANDLE_VALUE) return LastError();
  file = std::make_unique<WindowsReader>(handle, size);
#else
  const int fd = open(path.c_str(), O_RDONLY | O_CLOEXEC);
  if (fd < 0) return LastError();
  file = std::make_unique<PosixReader>(fd, size);
#endif
  return {};
}

std::error_code ReadFile(const std::filesystem::path& path,
                         std::string& contents) {
  std::error_code error;
  const auto size = std::filesystem::file_size(path, error);
  if (error) return error;
  contents.resize(static_cast<std::size_t>(size));
  std::ifstream in(path, std::ios::binary);
  // Reading less than the whole file must be an error: it would look like a
  // log that was cut off by a crash.
  if (!in.read(contents.data(), static_cast<std::streamsize>(size))) {
    return std::make_error_code(std::errc::io_error);
  }
  return {};
}

std::error_code RenameFile(const std::filesystem::path& from,
                           const std::filesystem::path& to) {
#ifdef _WIN32
  return MoveFileExW(from.c_str(), to.c_str(), MOVEFILE_WRITE_THROUGH)
             ? std::error_code{}
             : LastError();
#else
  if (rename(from.c_str(), to.c_str()) != 0) return LastError();
  return SyncFolder(to.parent_path());
#endif
}

std::error_code CreateCompleteFile(const std::filesystem::path& path,
                                   std::string_view contents,
                                   std::unique_ptr<WritableFile>& file) {
  const std::filesystem::path unfinished = path.string() + ".tmp";
  std::error_code error;
  std::filesystem::remove(unfinished, error);
  if (error) return error;
  std::unique_ptr<WritableFile> created;
  error = CreateWritableFile(unfinished, created);
  if (!error) error = created->Append(contents);
  if (!error) error = created->Sync();
  if (!error) error = RenameFile(unfinished, path);
  if (error) return error;
  file = std::move(created);
  return {};
}

std::filesystem::path NumberedFile(const std::filesystem::path& folder,
                                   std::uint64_t number,
                                   std::string_view extension) {
  char name[32];
  std::snprintf(name, sizeof(name), "%06llu",
                static_cast<unsigned long long>(number));
  return folder / (name + std::string(extension));
}

std::error_code FindNumberedFiles(const std::filesystem::path& folder,
                                  std::string_view extension,
                                  std::vector<std::uint64_t>& numbers) {
  numbers.clear();
  std::error_code error;
  std::filesystem::directory_iterator it(folder, error);
  for (; !error && it != std::filesystem::directory_iterator();
       it.increment(error)) {
    const std::filesystem::path& path = it->path();
    if (path.extension() != extension) continue;
    const std::string stem = path.stem().string();
    std::uint64_t number = 0;
    const char* const end = stem.data() + stem.size();
    const auto [stopped, parse_error] = std::from_chars(stem.data(), end, number);
    if (parse_error == std::errc{} && stopped == end && !stem.empty()) {
      numbers.push_back(number);
    }
  }
  if (error) return error;
  std::sort(numbers.begin(), numbers.end());
  return {};
}

std::error_code CreateFolder(const std::filesystem::path& path) {
  std::error_code error;
  const bool created = std::filesystem::create_directory(path, error);
  if (error || !created) return error;
#ifndef _WIN32
  return SyncFolder(path.parent_path());
#else
  return {};
#endif
}

std::error_code AcquireLock(const std::filesystem::path& path,
                            std::unique_ptr<FileLock>& lock) {
#ifdef _WIN32
  // Sharing nothing means nobody else can open the file while we have it.
  const HANDLE handle =
      CreateFileW(path.c_str(), GENERIC_READ | GENERIC_WRITE, 0, nullptr,
                  OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
  if (handle == INVALID_HANDLE_VALUE) {
    if (GetLastError() == ERROR_SHARING_VIOLATION) {
      return std::make_error_code(std::errc::device_or_resource_busy);
    }
    return LastError();
  }
  lock = std::make_unique<WindowsLock>(handle);
#else
  const int fd = open(path.c_str(), O_RDWR | O_CREAT | O_CLOEXEC, 0600);
  if (fd < 0) return LastError();
  auto held = std::make_unique<PosixLock>(fd);
  while (flock(fd, LOCK_EX | LOCK_NB) != 0) {
    if (errno == EINTR) continue;
    if (errno == EWOULDBLOCK) {
      return std::make_error_code(std::errc::device_or_resource_busy);
    }
    return LastError();
  }
  lock = std::move(held);
#endif
  return {};
}

}  // namespace lsm
