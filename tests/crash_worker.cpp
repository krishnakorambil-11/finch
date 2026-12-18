// The program that crash_test.py starts and kills.
//
//   crash_worker write <folder> <sync|nosync>   save batches until killed
//   crash_worker check <folder>                 check what was saved
//
// Batch n makes four writes, so a missing, partial, or half-applied batch
// shows up as a wrong value somewhere:
//   last     = n            a/<n> = n
//   temp/<n> = n            temp/<n-1> is deleted
//
// The skip list is tiny, so it is flushed every dozen or so batches, and kills
// often land part way through a flush.
#include <cstdio>
#include <cstdlib>
#include <memory>
#include <optional>
#include <string>
#include <string_view>

#include "engine.h"

namespace {

using Value = std::optional<std::string>;

int Fail(const std::string& message) {
  std::printf("error: %s\n", message.c_str());
  return 1;
}

// Exits on a read error, which would otherwise look like a missing value.
Value Get(const lsm::Engine& engine, const std::string& key) {
  Value value;
  if (const lsm::Status status = engine.Get(key, value); !status.ok()) {
    std::printf("error: %s\n", status.message().c_str());
    std::exit(1);
  }
  return value;
}

int LastBatch(const lsm::Engine& engine) {
  return std::stoi(Get(engine, "last").value_or("0"));
}

int WriteUntilKilled(lsm::Engine& engine) {
  std::printf("opened\n");
  std::fflush(stdout);
  for (int n = LastBatch(engine) + 1;; ++n) {
    const std::string number = std::to_string(n);
    lsm::WriteBatch batch;
    batch.Put("last", number);
    batch.Put("a/" + number, number);
    batch.Put("temp/" + number, number);
    batch.Delete("temp/" + std::to_string(n - 1));
    if (const lsm::Status status = engine.Write(batch); !status.ok()) {
      return Fail(status.message());
    }
    // Only now has the engine promised that the batch is saved.
    std::printf("%d\n", n);
    std::fflush(stdout);
  }
}

int Check(const lsm::Engine& engine) {
  const int last = LastBatch(engine);
  // One past the end, to catch pieces of a batch that should not be there.
  for (int n = 1; n <= last + 1; ++n) {
    const std::string number = std::to_string(n);
    if (Get(engine, "a/" + number) != (n <= last ? Value(number) : Value())) {
      return Fail("wrong value for a/" + number);
    }
    if (Get(engine, "temp/" + number) != (n == last ? Value(number) : Value())) {
      return Fail("wrong value for temp/" + number);
    }
  }
  std::printf("%d\n", last);
  return 0;
}

}  // namespace

int main(int argc, char** argv) {
  const std::string_view mode = argc > 2 ? argv[1] : "";
  lsm::Options options;
  options.skip_list_size = 4096;
  if (argc > 3 && std::string_view(argv[3]) == "nosync") {
    options.sync_mode = lsm::SyncMode::kNever;
  }
  if (mode != "write" && mode != "check") return Fail("bad arguments");

  std::unique_ptr<lsm::Engine> engine;
  const lsm::Status status = lsm::Engine::Open(argv[2], options, engine);
  if (!status.ok()) return Fail(status.message());
  return mode == "write" ? WriteUntilKilled(*engine) : Check(*engine);
}
