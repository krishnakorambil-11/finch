// The result of an engine operation: success, or a message saying what failed.
#pragma once

#include <string>
#include <utility>

namespace lsm {

class [[nodiscard]] Status {
 public:
  static Status Ok() { return Status(true, ""); }
  static Status Error(std::string message) {
    return Status(false, std::move(message));
  }

  bool ok() const { return ok_; }
  const std::string& message() const { return message_; }

 private:
  Status(bool ok, std::string message)
      : ok_(ok), message_(std::move(message)) {}

  bool ok_;
  std::string message_;
};

}  // namespace lsm
