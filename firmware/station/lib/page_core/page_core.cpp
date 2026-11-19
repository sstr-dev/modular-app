#include "page_core.h"

#include <cstdio>
#include <cstring>

namespace page {
namespace {

// Small, self-contained page: no external assets (the station may have no
// internet), readable on phones, light and dark.
constexpr char kHead[] =
    "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
    "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
    "<meta name=\"color-scheme\" content=\"light dark\">";
constexpr char kStyle[] =
    "<style>body{font-family:system-ui,sans-serif;max-width:40rem;margin:1rem auto;"
    "padding:0 1rem;line-height:1.4}h1{font-size:1.4rem}h2{font-size:1.05rem;margin-top:1.5rem;"
    "border-bottom:1px solid #8884;padding-bottom:.2rem}table{border-collapse:collapse;width:100%}"
    "td{padding:.2rem .4rem;vertical-align:top}td:first-child{color:#888;width:40%}"
    "form{margin:.6rem 0}label{display:block;margin:.4rem 0 .1rem}input{font:inherit;"
    "padding:.3rem;width:100%;box-sizing:border-box}button{font:inherit;padding:.35rem .9rem;"
    "margin-top:.5rem}.msg{padding:.5rem;border-radius:.3rem;background:#2a72;}"
    ".err{background:#d332}nav a{margin-right:1rem}.hint{color:#888;font-size:.9rem}</style>";

void open_page(std::string& out, const char* title, uint32_t refresh_s) {
  out += kHead;
  if (refresh_s > 0) {
    char refresh[64];
    std::snprintf(refresh, sizeof(refresh), "<meta http-equiv=\"refresh\" content=\"%lu\">",
                  static_cast<unsigned long>(refresh_s));
    out += refresh;
  }
  out += "<title>";
  append_escaped(out, title);
  out += "</title>";
  out += kStyle;
  out += "</head><body><nav><a href=\"/\">Status</a><a href=\"/settings\">Settings</a></nav><h1>";
  append_escaped(out, title);
  out += "</h1>";
}

void close_page(std::string& out) { out += "</body></html>"; }

void post_button(std::string& out, const char* action, const char* label,
                 const char* confirm = nullptr) {
  out += "<form method=\"post\" action=\"";
  out += action;
  out += "\"";
  if (confirm != nullptr) {
    out += " onsubmit=\"return confirm('";
    out += confirm;  // fixed texts only
    out += "')\"";
  }
  out += "><button type=\"submit\">";
  out += label;
  out += "</button></form>";
}

}  // namespace

void append_escaped(std::string& out, const char* text) {
  if (text == nullptr) {
    return;
  }
  for (const char* c = text; *c != '\0'; ++c) {
    switch (*c) {
      case '&':
        out += "&amp;";
        break;
      case '<':
        out += "&lt;";
        break;
      case '>':
        out += "&gt;";
        break;
      case '"':
        out += "&quot;";
        break;
      case '\'':
        out += "&#39;";
        break;
      default:
        out += *c;
    }
  }
}

uint32_t LoginGuard::wait_ms(uint32_t now_ms) const {
  if (lock_ms_ == 0) {
    return 0;
  }
  const uint32_t elapsed = now_ms - locked_at_ms_;
  return elapsed >= lock_ms_ ? 0 : lock_ms_ - elapsed;
}

void LoginGuard::failed(uint32_t now_ms) {
  if (failures_ < UINT8_MAX) {
    ++failures_;
  }
  if (failures_ < kFreeAttempts) {
    return;
  }
  lock_ms_ = lock_ms_ == 0 ? kFirstLockMs : (lock_ms_ * 2 > kMaxLockMs ? kMaxLockMs : lock_ms_ * 2);
  locked_at_ms_ = now_ms;
}

void LoginGuard::succeeded() {
  failures_ = 0;
  lock_ms_ = 0;
  locked_at_ms_ = 0;
}

void Sessions::add(const char* token, uint32_t now_ms) {
  Slot* target = &slots_[0];
  for (Slot& slot : slots_) {
    if (slot.token[0] == '\0') {
      target = &slot;
      break;
    }
    if (now_ms - slot.used_ms > now_ms - target->used_ms) {
      target = &slot;  // the least recently used
    }
  }
  std::snprintf(target->token, sizeof(target->token), "%s", token);
  target->used_ms = now_ms;
}

bool Sessions::touch(const char* token, uint32_t now_ms) {
  if (token == nullptr || std::strlen(token) != kSessionTokenBytes) {
    return false;
  }
  for (Slot& slot : slots_) {
    if (slot.token[0] == '\0' || std::strcmp(slot.token, token) != 0) {
      continue;
    }
    if (now_ms - slot.used_ms > kSessionIdleMs) {
      slot = Slot{};
      return false;
    }
    slot.used_ms = now_ms;
    return true;
  }
  return false;
}

void Sessions::remove(const char* token) {
  for (Slot& slot : slots_) {
    if (token != nullptr && slot.token[0] != '\0' && std::strcmp(slot.token, token) == 0) {
      slot = Slot{};
    }
  }
}

void Sessions::clear() {
  for (Slot& slot : slots_) {
    slot = Slot{};
  }
}

void cookie_value(const char* header, const char* name, char* out, size_t out_size) {
  if (out_size == 0) {
    return;
  }
  out[0] = '\0';
  if (header == nullptr || name == nullptr) {
    return;
  }
  const size_t name_length = std::strlen(name);
  const char* cursor = header;
  while (*cursor != '\0') {
    while (*cursor == ' ' || *cursor == ';') {
      ++cursor;
    }
    const char* end = std::strchr(cursor, ';');
    const size_t length = end != nullptr ? static_cast<size_t>(end - cursor) : std::strlen(cursor);
    if (length > name_length && std::strncmp(cursor, name, name_length) == 0 &&
        cursor[name_length] == '=') {
      const size_t value_length = length - name_length - 1;
      if (value_length < out_size) {
        std::memcpy(out, cursor + name_length + 1, value_length);
        out[value_length] = '\0';
      }
      return;
    }
    if (end == nullptr) {
      return;
    }
    cursor = end;
  }
}

std::string render_status(const char* title, const Row* rows, size_t count, uint32_t refresh_s) {
  std::string out;
  out.reserve(2048);
  open_page(out, title, refresh_s);
  bool table_open = false;
  for (size_t i = 0; i < count; ++i) {
    if (rows[i].value == nullptr) {
      if (table_open) {
        out += "</table>";
      }
      out += "<h2>";
      append_escaped(out, rows[i].label);
      out += "</h2><table>";
      table_open = true;
      continue;
    }
    if (!table_open) {
      out += "<table>";
      table_open = true;
    }
    out += "<tr><td>";
    append_escaped(out, rows[i].label);
    out += "</td><td>";
    append_escaped(out, rows[i].value);
    out += "</td></tr>";
  }
  if (table_open) {
    out += "</table>";
  }
  close_page(out);
  return out;
}

std::string render_settings(const Settings& settings) {
  std::string out;
  out.reserve(3072);
  open_page(out, settings.title, 0);
  if (settings.message != nullptr && settings.message[0] != '\0') {
    out += settings.message_error ? "<p class=\"msg err\">" : "<p class=\"msg\">";
    append_escaped(out, settings.message);
    out += "</p>";
  }
  if (!settings.pin_set) {
    out +=
        "<p>No PIN is set. Set one on the server under Administration &rarr; Devices "
        "(<em>Set PIN</em>, or when pairing). Until then the settings can only be changed "
        "over the serial console.</p>";
    close_page(out);
    return out;
  }
  if (!settings.logged_in) {
    if (settings.locked_s > 0) {
      char text[96];
      std::snprintf(text, sizeof(text),
                    "<p class=\"msg err\">Too many wrong PINs. Try again in %lu s.</p>",
                    static_cast<unsigned long>(settings.locked_s));
      out += text;
    }
    out +=
        "<form method=\"post\" action=\"/login\"><label for=\"pin\">PIN</label>"
        "<input id=\"pin\" name=\"pin\" type=\"password\" inputmode=\"numeric\" "
        "autocomplete=\"current-password\" maxlength=\"8\" required autofocus>"
        "<button type=\"submit\">Unlock</button></form>"
        "<p class=\"hint\">The PIN is set on the server under Administration &rarr; Devices.</p>";
    close_page(out);
    return out;
  }
  out +=
      "<h2>Wi-Fi</h2><form method=\"post\" action=\"/settings/wifi\">"
      "<label for=\"ssid\">Network (SSID)</label><input id=\"ssid\" name=\"ssid\" maxlength=\"32\" "
      "required value=\"";
  append_escaped(out, settings.ssid);
  out +=
      "\"><label for=\"password\">Password</label><input id=\"password\" name=\"password\" "
      "type=\"password\" maxlength=\"64\" autocomplete=\"new-password\" "
      "placeholder=\"empty for an open network\">"
      "<button type=\"submit\">Save and reconnect</button></form>"
      "<p class=\"hint\">With wrong settings the station is no longer reachable here; fix them "
      "over the serial console (<code>w</code>).</p>";
  out +=
      "<h2>Server</h2><form method=\"post\" action=\"/settings/server\">"
      "<label for=\"url\">Server URL</label><input id=\"url\" name=\"url\" maxlength=\"128\" "
      "placeholder=\"https://farm.example.com\" value=\"";
  append_escaped(out, settings.server_url);
  out += "\"><button type=\"submit\">Save</button></form>";
  out += "<h2>Station</h2>";
  if (settings.paired) {
    post_button(out, "/settings/unpair", "Unpair",
                "Unpair? The station shows a new pairing code and the PIN is removed.");
  }
  post_button(out, "/settings/restart", "Restart", "Restart the station?");
  post_button(out, "/logout", "Log out");
  close_page(out);
  return out;
}

const char* message_text(const char* code, bool& error) {
  struct Entry {
    const char* code;
    const char* text;
    bool error;
  };
  static const Entry kEntries[] = {
      {"wifi", "Wi-Fi saved; the station reconnects.", false},
      {"wifi-invalid",
       "SSID must be 1-32 bytes; the password 8-63 characters, 64 hex digits or empty.", true},
      {"server", "Server URL saved.", false},
      {"server-invalid", "Enter an http:// or https:// URL.", true},
      {"unpaired", "Unpaired. Pair the station again with the code on its display.", false},
      {"restart", "Restarting. Reload this page in a few seconds.", false},
      {"pin", "Wrong PIN.", true},
      {"locked", "Too many wrong PINs; wait and try again.", true},
      {"session", "Log in with the PIN first.", true},
      {"failed", "Could not store the setting.", true},
      {"logged-out", "Logged out.", false},
  };
  error = false;
  if (code == nullptr) {
    return "";
  }
  for (const Entry& entry : kEntries) {
    if (std::strcmp(entry.code, code) == 0) {
      error = entry.error;
      return entry.text;
    }
  }
  return "";
}

}  // namespace page
