// Hardware-free logic of the server connection, shared by the firmware and the
// native tests: server URL checks, JSON of the device API
// (docs/guide/devices.md), retry delays and the display line.
#pragma once

#include <cstddef>
#include <cstdint>

namespace backend {

constexpr size_t kMaxUrlBytes = 128;
constexpr size_t kMaxTokenBytes = 127;  // "dev.<32 hex>.<43 chars>" is ~80
constexpr size_t kPairingIdBytes = 36;  // UUID text
constexpr size_t kMaxSecretBytes = 63;
constexpr size_t kCodeBytes = 6;
constexpr size_t kMaxInventoryBytes = 1024;  // server: max 40 keys, 128-char texts
constexpr char kApiPrefix[] = "/api/v1";

enum class UrlError { kNone, kEmpty, kScheme, kHost, kLength };

// Checks and normalizes the server URL typed by the user: surrounding spaces,
// trailing "/" and a trailing "/api/v1" are removed ("http://10.0.0.5:8000/"
// -> "http://10.0.0.5:8000"). http:// and https:// (certificate checked
// against the public CA bundle). `out` is only written on success.
UrlError normalize_url(const char* input, char* out, size_t out_size);

// True for an https:// URL.
bool is_https(const char* url);
const char* url_error_text(UrlError error);

struct PairingStarted {
  char pairing_id[kPairingIdBytes + 1] = "";
  char secret[kMaxSecretBytes + 1] = "";
  char code[kCodeBytes + 1] = "";
  uint32_t poll_seconds = 3;
};

// Response of POST /devices/pairing; false if fields are missing or too long.
bool parse_pairing_started(const char* json, size_t length, PairingStarted& out);

// PBKDF2-HMAC-SHA256 of the local page PIN, as the server sends it (hex).
struct PinHash {
  char salt[65] = "";
  char hash[65] = "";
  uint32_t iterations = 0;
};

// {"salt", "hash", "iterations"}: salt 2-64 hex digits, hash 64, iterations
// 1000-100000; false otherwise.
bool parse_pin_hash(const char* json, size_t length, PinHash& out);

enum class PollResult { kInvalid, kPending, kApproved };

// Response of POST /devices/pairing/{id}/poll; the token only with kApproved.
// `pin` (optional) gets the PIN hash if the server sent one (`has_pin`).
PollResult parse_poll(const char* json, size_t length, char* token, size_t token_size,
                      PinHash* pin = nullptr, bool* has_pin = nullptr);

struct HeartbeatReply {
  uint32_t heartbeat_seconds = 60;
  bool has_token = false;  // a rotated token to store and use from now on
  char token[kMaxTokenBytes + 1] = "";
  char name[33] = "";            // device name, cut for the display
  uint32_t server_epoch = 0;     // server time (Unix seconds), 0 if missing
  bool has_command_key = false;  // a new key for signed requests to store
  char command_key[65] = "";     // 64 hex characters
};

// Response of POST /devices/heartbeat.
bool parse_heartbeat(const char* json, size_t length, HeartbeatReply& out);

// Request bodies; false if `out` is too small.
bool build_pairing_request(const char* firmware, char* out, size_t out_size);
bool build_poll_request(const char* secret, char* out, size_t out_size);
// `inventory_json` is a JSON object (hardware/software details) or null; the
// server stores it, so it is only sent after start and when it changed.
// `has_command_key` false asks the server for a (new) command key.
// `update_error` (optional) tells why the last firmware update failed.
bool build_heartbeat(const char* firmware, int rssi, uint32_t uptime_s, uint32_t free_heap,
                     bool has_command_key, const char* inventory_json, char* out, size_t out_size,
                     const char* update_error = nullptr);

// Tag scans (POST /nfc/device-scans) ----------------------------------------

enum class ScanKind { kSpool, kProfile, kUnknown, kError };

struct ScanReply {
  ScanKind kind = ScanKind::kUnknown;
  char uid[21] = "";
  char title[33] = "";     // spool or profile name, ASCII (see to_ascii)
  char material[17] = "";  // e.g. "PLA"
  bool has_color = false;
  uint32_t color_rgb = 0;  // 0xRRGGBB
  bool has_remaining = false;
  float remaining_g = 0.0f;
  char error[33] = "";  // kError: why the lookup failed
};

// Lookup of the tag on the reader, as the display shows it.
enum class ScanState {
  kNone,     // no lookup
  kPending,  // sent or waiting to be sent
  kDone,     // `ScanReply` holds the answer
  kFailed,   // not possible right now (offline, not paired, ...)
};

bool build_scan_request(const char* uid, char* out, size_t out_size);
bool parse_scan_reply(const char* json, size_t length, ScanReply& out);

// "PLA, 742 g left" / "PLA" / "742 g left" / "" for the display.
bool format_scan_detail(const ScanReply& scan, char* out, size_t out_size);

// Copies UTF-8 `text` as printable ASCII for the display's built-in font:
// German umlauts and sharp s are spelled out (ae, oe, ue, ss), other
// non-ASCII characters become '?'. Always terminates `out`.
void to_ascii(const char* text, char* out, size_t out_size);

// "#RRGGBB" -> 0xRRGGBB; false for anything else.
bool parse_hex_color(const char* text, uint32_t& rgb);

// 0xRRGGBB -> RGB565 for the display.
uint16_t rgb565(uint32_t rgb);

// Retry delay after failures: 2, 4, 8, ... seconds, capped at `max_s`.
class Backoff {
 public:
  explicit Backoff(uint32_t max_s = 60) : max_s_(max_s) {}
  uint32_t next_s();
  void reset() { failures_ = 0; }
  uint32_t failures() const { return failures_; }

 private:
  uint32_t max_s_;
  uint32_t failures_ = 0;
};

enum class LinkState {
  kNoUrl,     // no server configured
  kNoWifi,    // waiting for Wi-Fi
  kPairing,   // showing a pairing code
  kOnline,    // last heartbeat answered
  kOffline,   // server unreachable or error, retrying
  kDisabled,  // server answered 403
  kUpdating,  // downloading/flashing a firmware update (detail: "42%")
};

const char* state_name(LinkState state);

// One display line: "Server: online", "Server: pairing", "Server: offline
// (HTTP 500)", "Server: not set up", ... `detail` is optional ("" or null).
bool format_status_line(LinkState state, const char* detail, char* out, size_t out_size);

}  // namespace backend
