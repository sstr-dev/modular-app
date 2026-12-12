// Hardware-free logic of the station's local web page (docs/guide/devices.md,
// "Local page"), shared by the firmware and the native tests: the HTML of the
// status and settings pages, PIN login lockout, sessions and cookies.
//
// "/" shows the status to anyone in the LAN; "/settings" (Wi-Fi, server URL,
// unpair, restart) needs the PIN set by the server at pairing. The station
// keeps only a PBKDF2 hash of the PIN.
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>

namespace page {

constexpr char kSessionCookie[] = "sid";
constexpr size_t kSessionTokenBytes = 32;  // hex characters
constexpr size_t kMaxSessions = 4;
constexpr uint32_t kSessionIdleMs = 15u * 60u * 1000u;
constexpr uint8_t kFreeAttempts = 5;  // wrong PINs before the login locks
constexpr uint32_t kFirstLockMs = 60u * 1000u;
constexpr uint32_t kMaxLockMs = 15u * 60u * 1000u;

// Escapes & < > " ' for HTML text and attribute values.
void append_escaped(std::string& out, const char* text);

// Locks the PIN login after kFreeAttempts wrong PINs: 1 min, then doubling
// up to 15 min for each further wrong PIN. A correct PIN resets it.
class LoginGuard {
 public:
  // Milliseconds until a PIN may be tried again; 0 = now.
  uint32_t wait_ms(uint32_t now_ms) const;
  void failed(uint32_t now_ms);
  void succeeded();

 private:
  uint8_t failures_ = 0;
  uint32_t locked_at_ms_ = 0;
  uint32_t lock_ms_ = 0;
};

// Logged-in browsers; a session ends after kSessionIdleMs without a request.
class Sessions {
 public:
  // Adds a session (the oldest is dropped when all slots are used).
  void add(const char* token, uint32_t now_ms);
  // True for a live session; refreshes its idle time.
  bool touch(const char* token, uint32_t now_ms);
  void remove(const char* token);
  void clear();

 private:
  struct Slot {
    char token[kSessionTokenBytes + 1] = "";
    uint32_t used_ms = 0;
  };
  Slot slots_[kMaxSessions];
};

// Value of cookie `name` in a Cookie header ("a=1; sid=abc"); "" if missing
// or too long for `out`.
void cookie_value(const char* header, const char* name, char* out, size_t out_size);

// One line of the status page; a row without value is a section heading.
struct Row {
  const char* label = "";
  const char* value = nullptr;
};

// `refresh_s` > 0 reloads the page periodically.
std::string render_status(const char* title, const Row* rows, size_t count, uint32_t refresh_s);

struct Settings {
  const char* title = "";
  bool pin_set = false;
  bool logged_in = false;
  uint32_t locked_s = 0;      // login locked for this many seconds
  const char* message = "";   // result of the last action
  bool message_error = false;
  const char* ssid = "";
  const char* server_url = "";
  bool paired = false;
};

std::string render_settings(const Settings& settings);

// Text for a result code in the redirect after an action (?m=<code>); "" for
// unknown codes. `error` tells whether it reports a failure.
const char* message_text(const char* code, bool& error);

}  // namespace page
