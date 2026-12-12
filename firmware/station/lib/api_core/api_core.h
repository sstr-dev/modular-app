// Hardware-free logic of the station's local API (docs/guide/devices.md, "Local
// API"), shared by the firmware and the native tests: request signatures,
// replay protection, the server clock and the JSON answers.
//
// The server signs each request with the command key it handed out in a
// heartbeat reply:
//
//   X-Station-Time       Unix seconds
//   X-Station-Nonce      random hex, accepted once
//   X-Station-Signature  hex HMAC-SHA256(key, "METHOD\nPATH\nTIME\nNONCE\n" + body)
//
// and the station signs its answer with HMAC-SHA256(key, "STATUS\nNONCE\n" +
// body) in X-Station-Signature. The HMAC itself is computed by the caller
// (mbedtls on the device).
#pragma once

#include <cstddef>
#include <cstdint>

namespace api {

constexpr uint16_t kPort = 80;
constexpr size_t kKeyBytes = 32;
constexpr size_t kKeyHexBytes = kKeyBytes * 2;
constexpr size_t kSignatureHexBytes = 64;  // HMAC-SHA256
constexpr size_t kMaxNonceBytes = 64;
constexpr uint32_t kWindowS = 30;  // accepted clock difference
constexpr size_t kRememberedNonces = 32;
constexpr char kTimeHeader[] = "X-Station-Time";
constexpr char kNonceHeader[] = "X-Station-Nonce";
constexpr char kSignatureHeader[] = "X-Station-Signature";

// 64 hex characters -> 32 bytes; false for anything else.
bool parse_key(const char* hex, uint8_t* key);

// Hex text -> bytes; the number of bytes, 0 for odd length, non-hex or too
// long for `out`.
size_t from_hex(const char* hex, uint8_t* out, size_t out_size);

// "METHOD\nPATH\nTIME\nNONCE\n" (the body follows in the HMAC). Returns the
// length, 0 if `out` is too small.
size_t request_prefix(const char* method, const char* path, const char* time, const char* nonce,
                      char* out, size_t out_size);
// "STATUS\nNONCE\n" for the answer's signature.
size_t answer_prefix(int status, const char* nonce, char* out, size_t out_size);

// Bytes -> lowercase hex; `out` needs 2 * length + 1 bytes.
void to_hex(const uint8_t* bytes, size_t length, char* out);

// Compares two hex signatures in constant time (case-insensitive).
bool same_signature(const char* a, const char* b);

// Seconds since the last heartbeat added to the server time it reported.
class Clock {
 public:
  void set(uint32_t server_epoch, uint32_t now_ms);
  bool valid() const { return valid_; }
  // Current Unix time; false until the first heartbeat answered.
  bool now(uint32_t now_ms, uint32_t& epoch) const;

 private:
  bool valid_ = false;
  uint32_t epoch_ = 0;
  uint32_t at_ms_ = 0;
};

enum class Reject { kNone, kNoClock, kBadTime, kTooOld, kBadNonce, kReplayed };

const char* reject_text(Reject reason);

// Accepts each (time, nonce) once within the clock window. Remembers the
// last nonces; anything at or before the newest forgotten one is rejected,
// so a replay never slips through when the ring is full.
class ReplayGuard {
 public:
  Reject check(const char* time, const char* nonce, const Clock& clock, uint32_t now_ms);

 private:
  struct Entry {
    uint32_t time = 0;
    char nonce[kMaxNonceBytes + 1] = "";
  };
  Entry entries_[kRememberedNonces];
  size_t next_ = 0;
  uint32_t floor_ = 0;  // newest time dropped from the ring
};

// Answer of POST /api/v1/nfc/read. `memory` may be empty (tag without
// readable memory, e.g. MIFARE Classic: the UID identifies it).
struct TagRead {
  const char* uid = "";       // hex
  const char* tag_type = "";  // "NTAG215", "MIFARE Classic", ...
  bool type2 = false;         // NFC Forum Type 2 layout
  const uint8_t* memory = nullptr;
  size_t length = 0;
  const char* reader = "";
};
// Needs about 2 * length + 200 bytes; false if `out` is too small.
bool build_read_answer(const TagRead& tag, char* out, size_t out_size);

// {"error": "..."}
bool build_error(const char* message, char* out, size_t out_size);

// Body of POST /api/v1/ota: which image to download from the server and how
// to check it (docs/guide/devices.md "Firmware updates").
constexpr size_t kMaxOtaPathBytes = 96;
constexpr char kOtaPathPrefix[] = "/devices/firmware/";
struct OtaRequest {
  char path[kMaxOtaPathBytes + 1] = "";  // below /api/v1, e.g. /devices/firmware/<id>/image
  uint32_t size = 0;
  char sha256[65] = "";  // lower-case hex
  char version[65] = "";
};

// False for missing fields, a path outside kOtaPathPrefix (or with "..",
// "?", "#", "//"), size 0, or a SHA-256 that is not 64 hex digits.
bool parse_ota_request(const char* json, size_t length, OtaRequest& out);

// Body of POST /api/v1/nfc/write, as the server sends it to agents too:
// {"data": "<hex, whole 4-byte pages>", "start_block": <first page>,
//  "expect_uid": "<UID read before>"} (expect_uid optional).
constexpr size_t kMaxWriteBytes = 231 * 4;  // NTAG216 memory
struct WriteRequest {
  uint8_t data[kMaxWriteBytes] = {};
  size_t length = 0;
  uint16_t start_page = 0;
  char expect_uid[21] = "";  // upper-case hex, "" = any tag
};

// False for invalid hex, a length that is not whole pages, more than
// kMaxWriteBytes, a start page outside 0-255 or a UID that is no hex.
bool parse_write_request(const char* json, size_t length, WriteRequest& out);

// {"uid": "...", "written_blocks": [4, 5, ...]}; false if `out` is too small.
bool build_write_answer(const char* uid, const uint16_t* written, size_t count, char* out,
                        size_t out_size);

// Whole percent of `done` out of `total` (0 for total 0, at most 100).
uint8_t percent(uint32_t done, uint32_t total);

}  // namespace api
