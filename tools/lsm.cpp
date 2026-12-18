// The command line tool, for what only the user may do.
//
//   lsm purge <folder> <id>   remove a debug record from every file for good
//
// It opens the database itself, so it refuses to run while anything else,
// such as the server, has it open.

#include <cstdio>
#include <memory>
#include <string_view>

#include "engine.h"
#include "history.h"

namespace {

int Usage() {
  std::fprintf(stderr, "usage: lsm purge <folder> <id>\n");
  return 2;
}

int Fail(const lsm::Status& status) {
  std::fprintf(stderr, "lsm: %s\n", status.message().c_str());
  return 1;
}

}  // namespace

int main(int argc, char** argv) {
  if (argc != 4 || std::string_view(argv[1]) != "purge") return Usage();
  std::unique_ptr<lsm::Engine> engine;
  if (lsm::Status status =
          lsm::Engine::Open(argv[2], lsm::HistoryOptions(), engine);
      !status.ok()) {
    return Fail(status);
  }
  lsm::History history(*engine);
  if (lsm::Status status = history.Purge(argv[3]); !status.ok()) {
    return Fail(status);
  }
  std::printf("purged record %s\n", argv[3]);
  return 0;
}
