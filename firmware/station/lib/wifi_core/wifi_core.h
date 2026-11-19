// Hardware-free Wi-Fi logic, shared by the firmware and the native tests:
// parses and checks the credentials of the serial command `w` and formats the
// connection state for the display.
#pragma once

#include <cstddef>

namespace wifi {

constexpr size_t kMaxSsidBytes = 32;       // IEEE 802.11
constexpr size_t kMinPassphraseBytes = 8;  // WPA2 passphrase: 8..63 characters
constexpr size_t kMaxPassphraseBytes = 63;
constexpr size_t kPskHexBytes = 64;  // or the raw PSK as 64 hex digits

struct Credentials {
  char ssid[kMaxSsidBytes + 1] = "";
  char password[kPskHexBytes + 1] = "";  // empty = open network
};

enum class ParseError {
  kNone,
  kMissingSsid,
  kTooManyArguments,
  kUnterminatedQuote,
  kSsidLength,
  kPasswordLength,
};

// Parses `<ssid> [<password>]`. Arguments are separated by spaces; an argument
// with spaces goes in double quotes, inside them `\"` and `\\` stand for `"`
// and `\`. Without a password the network is treated as open. `out` is only
// filled on success.
ParseError parse_credentials(const char* args, Credentials& out);

// The same checks for an SSID and password given separately (local settings
// page); an empty password means an open network.
ParseError check_credentials(const char* ssid, const char* password, Credentials& out);

// Short English message for the serial log ("" for kNone).
const char* parse_error_text(ParseError error);

enum class LinkState { kNotConfigured, kConnecting, kConnected };

// One display line, e.g. "Wi-Fi: 192.168.1.20" (connected; `detail` = IP),
// "Wi-Fi: HomeNet..." or "Wi-Fi: NO_AP_FOUND" (connecting; `detail` = SSID or
// the last failure reason) and "Wi-Fi: not set up" (not configured). Cut to
// fit `out`; false if `out` is null or empty.
bool format_status_line(LinkState state, const char* detail, char* out, size_t out_size);

}  // namespace wifi
