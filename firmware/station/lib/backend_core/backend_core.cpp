#include "backend_core.h"

#include <ArduinoJson.h>

#include <cctype>
#include <cstdio>
#include <cstring>

namespace backend {
namespace {

bool copy_field(JsonVariantConst value, char* out, size_t out_size) {
  const char* text = value.as<const char*>();
  if (text == nullptr) {
    return false;
  }
  const size_t length = std::strlen(text);
  if (length + 1 > out_size) {
    return false;
  }
  std::memcpy(out, text, length + 1);
  return true;
}

bool ends_with(const char* text, size_t length, const char* suffix) {
  const size_t suffix_length = std::strlen(suffix);
  return length >= suffix_length &&
         std::strncmp(text + length - suffix_length, suffix, suffix_length) == 0;
}

}  // namespace

UrlError normalize_url(const char* input, char* out, size_t out_size) {
  if (input == nullptr) {
    return UrlError::kEmpty;
  }
  while (*input == ' ') {
    ++input;
  }
  size_t length = std::strlen(input);
  while (length > 0 && input[length - 1] == ' ') {
    --length;
  }
  if (length == 0) {
    return UrlError::kEmpty;
  }
  for (size_t i = 0; i < length; ++i) {
    if (std::isspace(static_cast<unsigned char>(input[i])) != 0) {
      return UrlError::kHost;
    }
  }
  constexpr char kHttp[] = "http://";
  constexpr char kHttps[] = "https://";
  size_t scheme_length = 0;
  if (length >= sizeof(kHttps) - 1 && std::strncmp(input, kHttps, sizeof(kHttps) - 1) == 0) {
    scheme_length = sizeof(kHttps) - 1;
  } else if (length >= sizeof(kHttp) - 1 && std::strncmp(input, kHttp, sizeof(kHttp) - 1) == 0) {
    scheme_length = sizeof(kHttp) - 1;
  } else {
    return UrlError::kScheme;
  }
  // Drop trailing slashes and an API prefix the user may have copied along.
  while (length > scheme_length && input[length - 1] == '/') {
    --length;
  }
  if (ends_with(input, length, kApiPrefix)) {
    length -= std::strlen(kApiPrefix);
    while (length > scheme_length && input[length - 1] == '/') {
      --length;
    }
  }
  const size_t host_start = scheme_length;
  if (length == host_start || input[host_start] == '/' || input[host_start] == ':') {
    return UrlError::kHost;
  }
  if (length > kMaxUrlBytes || length + 1 > out_size) {
    return UrlError::kLength;
  }
  std::memcpy(out, input, length);
  out[length] = '\0';
  return UrlError::kNone;
}

const char* url_error_text(UrlError error) {
  switch (error) {
    case UrlError::kNone:
      return "";
    case UrlError::kEmpty:
      return "usage: u <url>, e.g. u https://farm.example.org or u http://192.168.1.10:8000";
    case UrlError::kScheme:
      return "the URL must start with http:// or https://";
    case UrlError::kHost:
      return "the URL needs a host and must not contain spaces";
    case UrlError::kLength:
      return "the URL is too long (max 128 characters)";
  }
  return "";
}

bool is_https(const char* url) { return url != nullptr && std::strncmp(url, "https://", 8) == 0; }

bool parse_pairing_started(const char* json, size_t length, PairingStarted& out) {
  JsonDocument doc;
  if (deserializeJson(doc, json, length) != DeserializationError::Ok) {
    return false;
  }
  PairingStarted parsed;
  if (!copy_field(doc["pairing_id"], parsed.pairing_id, sizeof(parsed.pairing_id)) ||
      !copy_field(doc["secret"], parsed.secret, sizeof(parsed.secret)) ||
      !copy_field(doc["code"], parsed.code, sizeof(parsed.code)) ||
      std::strlen(parsed.code) != kCodeBytes) {
    return false;
  }
  const uint32_t poll = doc["poll_seconds"] | 3u;
  parsed.poll_seconds = poll == 0 ? 1 : poll;
  out = parsed;
  return true;
}

namespace {

bool is_hex_text(const char* text, size_t min_length, size_t max_length) {
  const size_t length = std::strlen(text);
  if (length < min_length || length > max_length || length % 2 != 0) {
    return false;
  }
  for (size_t i = 0; i < length; ++i) {
    if (std::isxdigit(static_cast<unsigned char>(text[i])) == 0) {
      return false;
    }
  }
  return true;
}

bool read_pin_hash(JsonVariantConst value, PinHash& out) {
  PinHash parsed;
  const uint32_t iterations = value["iterations"] | 0u;
  if (!copy_field(value["salt"], parsed.salt, sizeof(parsed.salt)) ||
      !copy_field(value["hash"], parsed.hash, sizeof(parsed.hash)) ||
      !is_hex_text(parsed.salt, 2, 64) || !is_hex_text(parsed.hash, 64, 64) || iterations < 1000 ||
      iterations > 100000) {
    return false;
  }
  parsed.iterations = iterations;
  out = parsed;
  return true;
}

}  // namespace

bool parse_pin_hash(const char* json, size_t length, PinHash& out) {
  JsonDocument doc;
  if (deserializeJson(doc, json, length) != DeserializationError::Ok) {
    return false;
  }
  return read_pin_hash(doc.as<JsonVariantConst>(), out);
}

PollResult parse_poll(const char* json, size_t length, char* token, size_t token_size, PinHash* pin,
                      bool* has_pin) {
  JsonDocument doc;
  if (deserializeJson(doc, json, length) != DeserializationError::Ok) {
    return PollResult::kInvalid;
  }
  if (has_pin != nullptr) {
    *has_pin = false;
  }
  const char* status = doc["status"].as<const char*>();
  if (status == nullptr) {
    return PollResult::kInvalid;
  }
  if (std::strcmp(status, "pending") == 0) {
    return PollResult::kPending;
  }
  if (std::strcmp(status, "approved") != 0 || token == nullptr ||
      !copy_field(doc["token"], token, token_size) || token[0] == '\0') {
    return PollResult::kInvalid;
  }
  if (!doc["pin"].isNull() && pin != nullptr) {
    // A broken PIN hash does not block pairing; the PIN can be set again.
    const bool valid = read_pin_hash(doc["pin"], *pin);
    if (has_pin != nullptr) {
      *has_pin = valid;
    }
  }
  return PollResult::kApproved;
}

bool parse_heartbeat(const char* json, size_t length, HeartbeatReply& out) {
  JsonDocument doc;
  if (deserializeJson(doc, json, length) != DeserializationError::Ok) {
    return false;
  }
  HeartbeatReply parsed;
  const uint32_t interval = doc["heartbeat_seconds"] | 60u;
  parsed.heartbeat_seconds = interval < 5 ? 5 : interval;
  const char* name = doc["name"].as<const char*>();
  if (name != nullptr) {
    std::snprintf(parsed.name, sizeof(parsed.name), "%s", name);  // cut to fit
  }
  if (!doc["token"].isNull()) {
    if (!copy_field(doc["token"], parsed.token, sizeof(parsed.token)) || parsed.token[0] == '\0') {
      return false;
    }
    parsed.has_token = true;
  }
  parsed.server_epoch = doc["server_epoch"] | 0u;
  if (!doc["command_key"].isNull()) {
    if (!copy_field(doc["command_key"], parsed.command_key, sizeof(parsed.command_key)) ||
        std::strlen(parsed.command_key) != sizeof(parsed.command_key) - 1) {
      return false;
    }
    parsed.has_command_key = true;
  }
  out = parsed;
  return true;
}

bool build_pairing_request(const char* firmware, char* out, size_t out_size) {
  JsonDocument doc;
  doc["kind"] = "station";
  doc["firmware"] = firmware;
  return measureJson(doc) < out_size && serializeJson(doc, out, out_size) > 0;
}

bool build_poll_request(const char* secret, char* out, size_t out_size) {
  JsonDocument doc;
  doc["secret"] = secret;
  return measureJson(doc) < out_size && serializeJson(doc, out, out_size) > 0;
}

bool build_heartbeat(const char* firmware, int rssi, uint32_t uptime_s, uint32_t free_heap,
                     bool has_command_key, const char* inventory_json, char* out, size_t out_size,
                     const char* update_error) {
  JsonDocument doc;
  doc["firmware"] = firmware;
  doc["has_command_key"] = has_command_key;
  if (update_error != nullptr && update_error[0] != '\0') {
    doc["update_error"] = update_error;
  }
  if (rssi < 0 && rssi >= -127) {  // 0 = unknown
    doc["rssi"] = rssi;
  }
  doc["uptime_s"] = uptime_s;
  if (free_heap > 0) {
    doc["free_heap"] = free_heap;
  }
  if (inventory_json != nullptr && inventory_json[0] != '\0') {
    JsonDocument inventory;
    if (deserializeJson(inventory, inventory_json) != DeserializationError::Ok ||
        !inventory.is<JsonObject>()) {
      return false;
    }
    doc["inventory"] = inventory;
  }
  return measureJson(doc) < out_size && serializeJson(doc, out, out_size) > 0;
}

bool build_scan_request(const char* uid, char* out, size_t out_size) {
  JsonDocument doc;
  doc["uid"] = uid;
  return measureJson(doc) < out_size && serializeJson(doc, out, out_size) > 0;
}

void to_ascii(const char* text, char* out, size_t out_size) {
  if (out == nullptr || out_size == 0) {
    return;
  }
  size_t length = 0;
  auto put = [&](const char* piece) {
    for (; *piece != '\0' && length + 1 < out_size; ++piece) {
      out[length++] = *piece;
    }
  };
  const auto* p = reinterpret_cast<const unsigned char*>(text == nullptr ? "" : text);
  while (*p != '\0' && length + 1 < out_size) {
    if (*p < 0x80) {
      const char plain[2] = {static_cast<char>(*p >= 0x20 && *p < 0x7F ? *p : '?'), '\0'};
      put(plain);
      ++p;
      continue;
    }
    // Two-byte sequences C3 xx cover the German letters.
    if (*p == 0xC3 && p[1] != '\0') {
      switch (p[1]) {
        case 0xA4:
          put("ae");
          break;
        case 0xB6:
          put("oe");
          break;
        case 0xBC:
          put("ue");
          break;
        case 0x84:
          put("Ae");
          break;
        case 0x96:
          put("Oe");
          break;
        case 0x9C:
          put("Ue");
          break;
        case 0x9F:
          put("ss");
          break;
        default:
          put("?");
          break;
      }
      p += 2;
      continue;
    }
    // Skip the whole multi-byte sequence of any other character.
    put("?");
    ++p;
    while ((*p & 0xC0) == 0x80) {
      ++p;
    }
  }
  out[length] = '\0';
}

bool parse_hex_color(const char* text, uint32_t& rgb) {
  if (text == nullptr || text[0] != '#' || std::strlen(text) != 7) {
    return false;
  }
  uint32_t value = 0;
  for (int i = 1; i < 7; ++i) {
    const char c = text[i];
    uint32_t digit = 0;
    if (c >= '0' && c <= '9') {
      digit = static_cast<uint32_t>(c - '0');
    } else if (c >= 'a' && c <= 'f') {
      digit = static_cast<uint32_t>(c - 'a' + 10);
    } else if (c >= 'A' && c <= 'F') {
      digit = static_cast<uint32_t>(c - 'A' + 10);
    } else {
      return false;
    }
    value = value * 16 + digit;
  }
  rgb = value;
  return true;
}

uint16_t rgb565(uint32_t rgb) {
  const uint32_t r = (rgb >> 16) & 0xFF;
  const uint32_t g = (rgb >> 8) & 0xFF;
  const uint32_t b = rgb & 0xFF;
  return static_cast<uint16_t>(((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3));
}

bool parse_scan_reply(const char* json, size_t length, ScanReply& out) {
  JsonDocument doc;
  if (deserializeJson(doc, json, length) != DeserializationError::Ok) {
    return false;
  }
  const char* kind = doc["kind"].as<const char*>();
  const char* uid = doc["uid"].as<const char*>();
  if (kind == nullptr || uid == nullptr) {
    return false;
  }
  ScanReply parsed;
  if (std::strcmp(kind, "spool") == 0) {
    parsed.kind = ScanKind::kSpool;
  } else if (std::strcmp(kind, "profile") == 0) {
    parsed.kind = ScanKind::kProfile;
  } else if (std::strcmp(kind, "unknown") == 0) {
    parsed.kind = ScanKind::kUnknown;
  } else if (std::strcmp(kind, "error") == 0) {
    parsed.kind = ScanKind::kError;
  } else {
    return false;
  }
  std::snprintf(parsed.uid, sizeof(parsed.uid), "%s", uid);
  to_ascii(doc["title"].as<const char*>(), parsed.title, sizeof(parsed.title));
  to_ascii(doc["material"].as<const char*>(), parsed.material, sizeof(parsed.material));
  to_ascii(doc["error"].as<const char*>(), parsed.error, sizeof(parsed.error));
  parsed.has_color = parse_hex_color(doc["color_hex"].as<const char*>(), parsed.color_rgb);
  if (doc["remaining_g"].is<float>()) {
    parsed.has_remaining = true;
    parsed.remaining_g = doc["remaining_g"].as<float>();
  }
  out = parsed;
  return true;
}

bool format_scan_detail(const ScanReply& scan, char* out, size_t out_size) {
  if (out == nullptr || out_size == 0) {
    return false;
  }
  char remaining[24] = "";
  if (scan.has_remaining) {
    const float grams = scan.remaining_g < 0.0f ? 0.0f : scan.remaining_g;
    std::snprintf(remaining, sizeof(remaining), "%.0f g left", static_cast<double>(grams));
  }
  if (scan.material[0] != '\0' && remaining[0] != '\0') {
    std::snprintf(out, out_size, "%s, %s", scan.material, remaining);
  } else {
    std::snprintf(out, out_size, "%s", scan.material[0] != '\0' ? scan.material : remaining);
  }
  return true;
}

uint32_t Backoff::next_s() {
  uint32_t delay = 2;
  for (uint32_t i = 0; i < failures_ && delay < max_s_; ++i) {
    delay *= 2;
  }
  if (failures_ < 32) {
    ++failures_;
  }
  return delay < max_s_ ? delay : max_s_;
}

const char* state_name(LinkState state) {
  switch (state) {
    case LinkState::kNoUrl:
      return "not set up";
    case LinkState::kNoWifi:
      return "waiting for Wi-Fi";
    case LinkState::kPairing:
      return "pairing";
    case LinkState::kOnline:
      return "online";
    case LinkState::kOffline:
      return "offline";
    case LinkState::kDisabled:
      return "device disabled";
    case LinkState::kUpdating:
      return "updating firmware";
  }
  return "";
}

bool format_status_line(LinkState state, const char* detail, char* out, size_t out_size) {
  if (out == nullptr || out_size == 0) {
    return false;
  }
  if (detail != nullptr && detail[0] != '\0') {
    std::snprintf(out, out_size, "Server: %s (%s)", state_name(state), detail);
  } else {
    std::snprintf(out, out_size, "Server: %s", state_name(state));
  }
  return true;
}

}  // namespace backend
