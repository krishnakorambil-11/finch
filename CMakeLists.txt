cmake_minimum_required(VERSION 3.20)
project(lsm_engine LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

option(LSM_PYTHON "Build the Python module the MCP server uses" OFF)
if(LSM_PYTHON)
  # The module is a shared library, so everything linked into it must be too.
  set(CMAKE_POSITION_INDEPENDENT_CODE ON)
endif()

set(LSM_SANITIZE "" CACHE STRING
    "Sanitizers to build with: \"address,undefined\" or \"thread\"")

include(FetchContent)
FetchContent_Declare(
  googletest
  GIT_REPOSITORY https://github.com/google/googletest.git
  GIT_TAG v1.15.2
  GIT_SHALLOW TRUE)
set(INSTALL_GTEST OFF CACHE BOOL "" FORCE)
set(BUILD_GMOCK OFF CACHE BOOL "" FORCE)
FetchContent_MakeAvailable(googletest)

FetchContent_Declare(
  crc32c
  GIT_REPOSITORY https://github.com/google/crc32c.git
  GIT_TAG 1.1.2
  GIT_SHALLOW TRUE
  GIT_SUBMODULES "")
set(CRC32C_BUILD_TESTS OFF CACHE BOOL "" FORCE)
set(CRC32C_BUILD_BENCHMARKS OFF CACHE BOOL "" FORCE)
set(CRC32C_USE_GLOG OFF CACHE BOOL "" FORCE)
set(CRC32C_INSTALL OFF CACHE BOOL "" FORCE)
# crc32c asks for a CMake version older than CMake 4 accepts.
set(CMAKE_POLICY_VERSION_MINIMUM 3.5)
FetchContent_MakeAvailable(crc32c)
unset(CMAKE_POLICY_VERSION_MINIMUM)

# Set after the libraries so our warning rules apply only to our own code.
if(MSVC)
  # /utf-8: sources are UTF-8. /EHsc: standard C++ exceptions.
  add_compile_options(/W4 /WX /permissive- /utf-8 /EHsc)
else()
  add_compile_options(-Wall -Wextra -Wpedantic -Werror)
endif()
if(LSM_SANITIZE)
  add_compile_options(-fsanitize=${LSM_SANITIZE} -fno-sanitize-recover=all
                      -fno-omit-frame-pointer)
  add_link_options(-fsanitize=${LSM_SANITIZE})
endif()

enable_testing()
include(GoogleTest)

add_library(lsm src/bloom.cpp src/commits.cpp src/engine.cpp src/files.cpp
            src/history.cpp
            src/manifest.cpp
            src/merging_iterator.cpp src/records.cpp src/skip_list.cpp
            src/table.cpp
            src/wal_record.cpp src/wal_writer.cpp src/write_batch.cpp)
target_include_directories(lsm PUBLIC src)
target_link_libraries(lsm PRIVATE crc32c)

add_executable(lsm_tests tests/bloom_test.cpp tests/coding_test.cpp
               tests/commits_test.cpp
               tests/engine_test.cpp tests/history_test.cpp
               tests/manifest_test.cpp tests/merging_iterator_test.cpp
               tests/model_test.cpp
               tests/skip_list_test.cpp tests/table_test.cpp
               tests/wal_record_test.cpp tests/wal_writer_test.cpp)
target_link_libraries(lsm_tests PRIVATE lsm GTest::gtest_main)
gtest_discover_tests(lsm_tests)

find_package(Python3 REQUIRED COMPONENTS Interpreter)
if(LSM_PYTHON)
  find_package(Python 3.11 REQUIRED COMPONENTS Interpreter Development.Module)
  FetchContent_Declare(
    pybind11
    GIT_REPOSITORY https://github.com/pybind/pybind11.git
    GIT_TAG v3.1.0
    GIT_SHALLOW TRUE)
  FetchContent_MakeAvailable(pybind11)
  pybind11_add_module(finch_engine server/engine_module.cpp)
  target_link_libraries(finch_engine PRIVATE lsm)
  set_target_properties(finch_engine PROPERTIES
                        LIBRARY_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/python)
  add_test(NAME python_tests
           COMMAND Python::Interpreter -m pytest -q -p no:cacheprovider
                   ${CMAKE_SOURCE_DIR}/server/tests)
  set_tests_properties(python_tests PROPERTIES
                       ENVIRONMENT "FINCH_ENGINE_PATH=${CMAKE_BINARY_DIR}/python")
endif()

add_executable(lsm_tool tools/lsm.cpp)
set_target_properties(lsm_tool PROPERTIES OUTPUT_NAME lsm)
target_link_libraries(lsm_tool PRIVATE lsm)
# Purging nothing still opens the database, and says there is no record.
add_test(NAME lsm_purge_missing_record
         COMMAND lsm_tool purge ${CMAKE_BINARY_DIR}/lsm_tool_test 00000001)
set_tests_properties(lsm_purge_missing_record PROPERTIES
                     PASS_REGULAR_EXPRESSION "no record 00000001")

add_executable(crash_worker tests/crash_worker.cpp)
target_link_libraries(crash_worker PRIVATE lsm)
add_test(NAME CrashTest
         COMMAND Python3::Interpreter ${CMAKE_SOURCE_DIR}/tests/crash_test.py
                 $<TARGET_FILE:crash_worker>)
set_tests_properties(CrashTest PROPERTIES TIMEOUT 300)
