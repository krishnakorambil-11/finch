// The engine as a Python module, for the MCP server:
//
//   import finch_engine
//   db = finch_engine.Database("data")
//   record_id = db.create({"error": "timeout connecting to postgres"})
//   db.search("postgres")  # ["00000001"]
//
// Every call lets go of Python's global lock while the engine works, so
// several server threads can use one database at once. Purging is left out
// on purpose: only the lsm command may do that.

#include <pybind11/pybind11.h>
#include <pybind11/stl.h>
#include <pybind11/stl/filesystem.h>

#include <cstdint>
#include <filesystem>
#include <memory>
#include <optional>
#include <shared_mutex>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "commits.h"
#include "engine.h"
#include "files.h"
#include "history.h"

namespace py = pybind11;

namespace {

// Raised in Python as finch_engine.EngineError.
class EngineError : public std::runtime_error {
 public:
  using std::runtime_error::runtime_error;
};

void Check(const lsm::Status& status) {
  if (!status.ok()) throw EngineError(status.message());
}

// Keeps any Engine from opening a folder, so that its files can be copied.
class FolderLock {
 public:
  explicit FolderLock(const std::filesystem::path& folder) {
    const std::error_code error = lsm::AcquireLock(folder / "LOCK", lock_);
    if (error == std::errc::device_or_resource_busy) {
      throw EngineError("the database is open. Stop finch first");
    }
    if (error) throw EngineError("can't lock the database: " + error.message());
  }
  void Release() { lock_.reset(); }

 private:
  std::unique_ptr<lsm::FileLock> lock_;
};

class Database {
 public:
  Database(const std::filesystem::path& folder, bool sync_every_write) {
    lsm::Options options;
    options.sync_mode = sync_every_write ? lsm::SyncMode::kEveryWrite
                                         : lsm::SyncMode::kNever;
    Check(lsm::Engine::Open(folder, lsm::HistoryOptions(options), engine_));
    history_ = std::make_unique<lsm::History>(*engine_);
    commits_ = std::make_unique<lsm::Commits>(*engine_);
  }

  // Waits for calls under way, then closes. Later calls fail.
  void Close() {
    const std::unique_lock lock(mutex_);
    commits_.reset();
    history_.reset();
    engine_.reset();
  }

  std::string Create(const lsm::Fields& fields) {
    const std::shared_lock lock(mutex_);
    std::string id;
    Check(History().Create(fields, id));
    return id;
  }

  void Update(const std::string& id, const lsm::Fields& fields) {
    const std::shared_lock lock(mutex_);
    Check(History().Update(id, fields));
  }

  std::optional<lsm::Fields> Read(const std::string& id) {
    const std::shared_lock lock(mutex_);
    std::optional<lsm::Fields> fields;
    Check(History().Read(id, fields));
    return fields;
  }

  std::vector<lsm::History::Version> Versions(const std::string& id) {
    const std::shared_lock lock(mutex_);
    std::vector<lsm::History::Version> versions;
    Check(History().Versions(id, versions));
    return versions;
  }

  void Delete(const std::string& id) {
    const std::shared_lock lock(mutex_);
    Check(History().Delete(id));
  }

  void Restore(const std::string& id, std::uint64_t sequence) {
    const std::shared_lock lock(mutex_);
    Check(History().Restore(id, sequence));
  }

  std::vector<std::string> Search(const std::string& query,
                                  std::size_t limit) {
    const std::shared_lock lock(mutex_);
    std::vector<std::string> ids;
    Check(History().Search(query, limit, ids));
    return ids;
  }

  std::vector<lsm::LevelStats> Stats() {
    const std::shared_lock lock(mutex_);
    return Engine().Stats();
  }

  lsm::Engine::SkipListStats SkipListUsage() {
    const std::shared_lock lock(mutex_);
    return Engine().SkipListUsage();
  }

  lsm::Engine::FilterStats FilterUsage() {
    const std::shared_lock lock(mutex_);
    return Engine().FilterUsage();
  }

  std::uint64_t LastSequence() {
    const std::shared_lock lock(mutex_);
    return Engine().LastSequence();
  }

  bool AddCommit(const lsm::Commit& commit) {
    const std::shared_lock lock(mutex_);
    bool added = false;
    Check(Commits().Add(commit, added));
    return added;
  }

  std::optional<lsm::Commit> ReadCommit(const std::string& repo,
                                        const std::string& hash) {
    const std::shared_lock lock(mutex_);
    std::optional<lsm::Commit> commit;
    Check(Commits().Read(repo, hash, commit));
    return commit;
  }

  std::vector<lsm::Commit> SearchCommits(const std::string& query,
                                         const std::string& repo,
                                         std::size_t limit) {
    const std::shared_lock lock(mutex_);
    std::vector<lsm::Commit> commits;
    Check(Commits().Search(query, repo, limit, commits));
    return commits;
  }

  lsm::Engine::ReadExplanation Explain(const std::string& key) {
    const std::shared_lock lock(mutex_);
    lsm::Engine::ReadExplanation explanation;
    Check(Engine().Explain(key, explanation));
    return explanation;
  }

 private:
  lsm::Engine& Engine() {
    if (!engine_) throw EngineError("the database is closed");
    return *engine_;
  }
  lsm::History& History() {
    if (!history_) throw EngineError("the database is closed");
    return *history_;
  }
  lsm::Commits& Commits() {
    if (!commits_) throw EngineError("the database is closed");
    return *commits_;
  }

  // Calls share it; closing takes it alone.
  std::shared_mutex mutex_;
  std::unique_ptr<lsm::Engine> engine_;
  std::unique_ptr<lsm::History> history_;
  std::unique_ptr<lsm::Commits> commits_;
};

}  // namespace

PYBIND11_MODULE(finch_engine, m) {
  m.doc() = "The finch storage engine and its debug history.";
  py::register_exception<EngineError>(m, "EngineError", PyExc_RuntimeError);

  py::class_<lsm::History::Version>(m, "Version")
      .def_readonly("sequence", &lsm::History::Version::sequence)
      .def_readonly("deleted", &lsm::History::Version::deleted)
      .def_readonly("fields", &lsm::History::Version::fields);

  py::class_<lsm::LevelStats>(m, "LevelStats")
      .def_readonly("tables", &lsm::LevelStats::tables)
      .def_readonly("bytes", &lsm::LevelStats::bytes);

  // What a read looked at. Sources and results are plain words, for the
  // server to pass on.
  using Step = lsm::Engine::ReadStep;
  py::class_<Step>(m, "ReadStep")
      .def_property_readonly("source",
                             [](const Step& step) {
                               switch (step.source) {
                                 case Step::Source::kSkipList:
                                   return "skip list";
                                 case Step::Source::kFlushingSkipList:
                                   return "skip list being flushed";
                                 case Step::Source::kTable:
                                   return "table";
                               }
                               return "unknown";
                             })
      .def_property_readonly("result",
                             [](const Step& step) {
                               switch (step.result) {
                                 case Step::Result::kFound:
                                   return "found";
                                 case Step::Result::kNotHere:
                                   return "not here";
                                 case Step::Result::kOutsideRange:
                                   return "outside range";
                                 case Step::Result::kFilterSaidNo:
                                   return "filter said no";
                               }
                               return "unknown";
                             })
      .def_readonly("table", &Step::table)
      .def_readonly("level", &Step::level);

  // The version a read found. Its value is left out: the server reads
  // records through the history.
  py::class_<lsm::Engine::Version>(m, "FoundVersion")
      .def_readonly("sequence", &lsm::Engine::Version::sequence)
      .def_readonly("deleted", &lsm::Engine::Version::deleted);

  using Explanation = lsm::Engine::ReadExplanation;
  py::class_<Explanation>(m, "ReadExplanation")
      .def_readonly("sequence", &Explanation::sequence)
      .def_readonly("found", &Explanation::found)
      .def_readonly("steps", &Explanation::steps)
      .def_readonly("tables_unread", &Explanation::tables_unread);

  py::class_<lsm::Commit>(m, "Commit")
      .def(py::init([](std::string repo, std::string hash, std::int64_t time,
                       std::string message, std::vector<std::string> files) {
             return lsm::Commit{std::move(repo), std::move(hash), time,
                                std::move(message), std::move(files)};
           }),
           py::arg("repo"), py::arg("hash"), py::arg("time"),
           py::arg("message"), py::arg("files") = std::vector<std::string>())
      .def_readonly("repo", &lsm::Commit::repo)
      .def_readonly("hash", &lsm::Commit::hash)
      .def_readonly("time", &lsm::Commit::time)
      .def_readonly("message", &lsm::Commit::message)
      .def_readonly("files", &lsm::Commit::files)
      .def("__eq__", [](const lsm::Commit& a, const lsm::Commit& b) {
        return a == b;
      });

  using SkipListStats = lsm::Engine::SkipListStats;
  py::class_<SkipListStats>(m, "SkipListStats")
      .def_readonly("bytes", &SkipListStats::bytes)
      .def_readonly("limit", &SkipListStats::limit)
      .def_readonly("flushing", &SkipListStats::flushing);

  using FilterStats = lsm::Engine::FilterStats;
  py::class_<FilterStats>(m, "FilterStats")
      .def_readonly("checks", &FilterStats::checks)
      .def_readonly("said_no", &FilterStats::said_no)
      .def_readonly("false_positives", &FilterStats::false_positives);

  py::class_<FolderLock>(m, "FolderLock")
      .def(py::init<const std::filesystem::path&>(), py::arg("folder"))
      .def("__enter__", [](FolderLock& lock) -> FolderLock& { return lock; },
           py::return_value_policy::reference)
      .def("__exit__", [](FolderLock& lock, const py::args&) { lock.Release(); });

  using Release = py::call_guard<py::gil_scoped_release>;
  py::class_<Database>(m, "Database")
      .def(py::init<const std::filesystem::path&, bool>(), py::arg("folder"),
           py::arg("sync_every_write") = true, Release())
      .def("close", &Database::Close, Release())
      .def("__enter__", [](Database& db) -> Database& { return db; },
           py::return_value_policy::reference)
      .def("__exit__",
           [](Database& db, const py::args&) {
             const py::gil_scoped_release release;
             db.Close();
           })
      .def("create", &Database::Create, py::arg("fields"), Release())
      .def("update", &Database::Update, py::arg("id"), py::arg("fields"),
           Release())
      .def("read", &Database::Read, py::arg("id"), Release())
      .def("versions", &Database::Versions, py::arg("id"), Release())
      .def("delete", &Database::Delete, py::arg("id"), Release())
      .def("restore", &Database::Restore, py::arg("id"), py::arg("sequence"),
           Release())
      .def("search", &Database::Search, py::arg("query"),
           py::arg("limit") = 20, Release())
      .def("stats", &Database::Stats, Release())
      .def("last_sequence", &Database::LastSequence, Release())
      .def("skip_list_usage", &Database::SkipListUsage, Release())
      .def("filter_usage", &Database::FilterUsage, Release())
      .def("explain", &Database::Explain, py::arg("key"), Release())
      .def("add_commit", &Database::AddCommit, py::arg("commit"), Release())
      .def("read_commit", &Database::ReadCommit, py::arg("repo"),
           py::arg("hash"), Release())
      .def("search_commits", &Database::SearchCommits, py::arg("query"),
           py::arg("repo") = "", py::arg("limit") = 20, Release());
}
