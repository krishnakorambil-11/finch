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

#include "engine.h"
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

class Database {
 public:
  Database(const std::filesystem::path& folder, bool sync_every_write) {
    lsm::Options options;
    options.sync_mode = sync_every_write ? lsm::SyncMode::kEveryWrite
                                         : lsm::SyncMode::kNever;
    Check(lsm::Engine::Open(folder, lsm::HistoryOptions(options), engine_));
    history_ = std::make_unique<lsm::History>(*engine_);
  }

  // Waits for calls under way, then closes. Later calls fail.
  void Close() {
    const std::unique_lock lock(mutex_);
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

  std::uint64_t LastSequence() {
    const std::shared_lock lock(mutex_);
    return Engine().LastSequence();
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

  // Calls share it; closing takes it alone.
  std::shared_mutex mutex_;
  std::unique_ptr<lsm::Engine> engine_;
  std::unique_ptr<lsm::History> history_;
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
      .def("last_sequence", &Database::LastSequence, Release());
}
