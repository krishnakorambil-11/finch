// The format of one record in the write-ahead log (WAL).
//
//   length (4 bytes) | checksum of length (4) | checksum of payload (4) | payload
//
// The length has its own checksum so that it can be trusted before it is used.
// Otherwise a damaged length could point past the end of the log and look just
// like a record cut off by a crash, hiding every record after it.
#pragma once

#include <cstddef>
#include <string>
#include <string_view>

namespace lsm {

inline constexpr std::size_t kWalHeaderSize = 12;
inline constexpr std::size_t kMaxWalPayloadSize = 64 * 1024 * 1024;

enum class WalReadResult {
  kRecord,   // A complete, undamaged record was read.
  kEnd,      // Nothing is left to read.
  kCutOff,   // The log ends partway through a record.
  kDamaged,  // The bytes don't match their checksum.
};

// Append `payload` to `log` as one record. Returns false and changes nothing
// if the payload is larger than kMaxWalPayloadSize.
[[nodiscard]] bool AppendWalRecord(std::string& log, std::string_view payload);

// Read the record at the front of `log`. On kRecord, `payload` points into
// `log`'s bytes and `log` moves past the record. Otherwise both are unchanged.
[[nodiscard]] WalReadResult ReadWalRecord(std::string_view& log,
                                          std::string_view& payload);

// Whether an undamaged record starts anywhere after the front of `log`. Used
// when the front record is damaged: its length can't be trusted, so this tries
// every position.
//
// A power cut can garble the last record, which was never reported as saved.
// If a good record follows, the damaged one had been saved, and is lost.
[[nodiscard]] bool HasLaterWalRecord(std::string_view log);

}  // namespace lsm
