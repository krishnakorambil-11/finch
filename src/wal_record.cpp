#include "wal_record.h"

#include <crc32c/crc32c.h>

#include <cstdint>

#include "coding.h"

namespace lsm {

bool AppendWalRecord(std::string& log, std::string_view payload) {
  if (payload.size() > kMaxWalPayloadSize) return false;

  std::string length;
  PutFixed32(length, static_cast<std::uint32_t>(payload.size()));

  log.append(length);
  PutFixed32(log, crc32c::Crc32c(length));
  PutFixed32(log, crc32c::Crc32c(payload.data(), payload.size()));
  log.append(payload);
  return true;
}

WalReadResult ReadWalRecord(std::string_view& log, std::string_view& payload) {
  if (log.empty()) return WalReadResult::kEnd;

  std::string_view rest = log;
  const std::string_view length_bytes = rest.substr(0, sizeof(std::uint32_t));
  std::uint32_t length = 0;
  std::uint32_t length_checksum = 0;
  std::uint32_t payload_checksum = 0;
  if (!GetFixed32(rest, length) || !GetFixed32(rest, length_checksum) ||
      !GetFixed32(rest, payload_checksum)) {
    return WalReadResult::kCutOff;
  }

  if (crc32c::Crc32c(length_bytes.data(), length_bytes.size()) !=
      length_checksum) {
    return WalReadResult::kDamaged;
  }
  if (rest.size() < length) return WalReadResult::kCutOff;

  const std::string_view body = rest.substr(0, length);
  if (crc32c::Crc32c(body.data(), body.size()) != payload_checksum) {
    return WalReadResult::kDamaged;
  }

  rest.remove_prefix(length);
  log = rest;
  payload = body;
  return WalReadResult::kRecord;
}

bool HasLaterWalRecord(std::string_view log) {
  std::string_view payload;
  while (!log.empty()) {
    log.remove_prefix(1);
    std::string_view rest = log;
    if (ReadWalRecord(rest, payload) == WalReadResult::kRecord) return true;
  }
  return false;
}

}  // namespace lsm
