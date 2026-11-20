#include "api_core.h"

#include <ArduinoJson.h>

#include <cctype>
#include <cstdio>
#include <cstring>

namespace api {
namespace {

constexpr size_t kMinNonceBytes = 8;
constexpr size_t kMaxTimeDigits = 10;

int hex_value(char c) {
  if (c >= '0' && c <= '9') {
    return c - '0';
  }
  c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
  if (c >= 'a' && c <= 'f') {
    return c - 'a' + 10;
  }
  return -1;
}

bool parse_time(const char* text, uint32_t& out) {
  if (text == nullptr || text[0] == '\0' || std::strlen(text) > kMaxTimeDigits) {
    return false;
  }
  uint64_t value = 0;
  for (const char* c = text; *c != '\0'; ++c) {
    if (*c < '0' || *c > '9') {
      return false;
    }
    value = value * 10 + static_cast<uint64_t>(*c - '0');
  }
  if (value > UINT32_MAX) {
    return false;
  }
  out = static_cast<uint32_t>(value);
  return true;
}

bool valid_nonce(const char* nonce) {
  if (nonce == nullptr) {
    return false;
  }
  const size_t length = std::strlen(nonce);
  if (length < kMinNonceBytes || length > kMaxNonceBytes) {
    return false;
  }
  for (size_t i = 0; i < length; ++i) {
    if (hex_value(nonce[i]) < 0) {
      return false;
    }
  }
  return true;
}

bool serialize(const JsonDocument& doc, char* out, size_t out_size) {
  return measureJson(doc) < out_size && serializeJson(doc, out, out_size) > 0;
}

}  // namespace

bool parse_key(const char* hex, uint8_t* key) {
  return hex != nullptr && std::strlen(hex) == kKeyHexBytes &&
         from_hex(hex, key, kKeyBytes) == kKeyBytes;
}

size_t from_hex(const char* hex, uint8_t* out, size_t out_size) {
  if (hex == nullptr) {
    return 0;
  }
  const size_t length = std::strlen(hex);
  if (length % 2 != 0 || length / 2 > out_size) {
    return 0;
  }
  for (size_t i = 0; i < length / 2; ++i) {
    const int high = hex_value(hex[2 * i]);
    const int low = hex_value(hex[2 * i + 1]);
    if (high < 0 || low < 0) {
      return 0;
    }
    out[i] = static_cast<uint8_t>(high << 4 | low);
  }
  return length / 2;
}

size_t request_prefix(const char* method, const char* path, const char* time, const char* nonce,
                      char* out, size_t out_size) {
  const int length = std::snprintf(out, out_size, "%s\n%s\n%s\n%s\n", method, path, time, nonce);
  return length > 0 && static_cast<size_t>(length) < out_size ? static_cast<size_t>(length) : 0;
}

size_t answer_prefix(int status, const char* nonce, char* out, size_t out_size) {
  const int length = std::snprintf(out, out_size, "%d\n%s\n", status, nonce);
  return length > 0 && static_cast<size_t>(length) < out_size ? static_cast<size_t>(length) : 0;
}

void to_hex(const uint8_t* bytes, size_t length, char* out) {
  static const char kDigits[] = "0123456789abcdef";
  for (size_t i = 0; i < length; ++i) {
    out[2 * i] = kDigits[bytes[i] >> 4];
    out[2 * i + 1] = kDigits[bytes[i] & 0x0F];
  }
  out[2 * length] = '\0';
}

bool same_signature(const char* a, const char* b) {
  if (a == nullptr || b == nullptr || std::strlen(a) != kSignatureHexBytes ||
      std::strlen(b) != kSignatureHexBytes) {
    return false;
  }
  uint8_t difference = 0;
  for (size_t i = 0; i < kSignatureHexBytes; ++i) {
    difference |= static_cast<uint8_t>(std::tolower(static_cast<unsigned char>(a[i])) ^
                                       std::tolower(static_cast<unsigned char>(b[i])));
  }
  return difference == 0;
}

void Clock::set(uint32_t server_epoch, uint32_t now_ms) {
  epoch_ = server_epoch;
  at_ms_ = now_ms;
  valid_ = server_epoch != 0;
}

bool Clock::now(uint32_t now_ms, uint32_t& epoch) const {
  if (!valid_) {
    return false;
  }
  epoch = epoch_ + (now_ms - at_ms_) / 1000;  // unsigned: survives the millis() wrap
  return true;
}

const char* reject_text(Reject reason) {
  switch (reason) {
    case Reject::kNone:
      return "";
    case Reject::kNoClock:
      return "No server time yet (wait for a heartbeat)";
    case Reject::kBadTime:
      return "Missing or invalid request time";
    case Reject::kTooOld:
      return "Request time outside the accepted window";
    case Reject::kBadNonce:
      return "Missing or invalid nonce";
    case Reject::kReplayed:
      return "Request already seen";
  }
  return "Rejected";
}

Reject ReplayGuard::check(const char* time, const char* nonce, const Clock& clock,
                          uint32_t now_ms) {
  uint32_t now = 0;
  if (!clock.now(now_ms, now)) {
    return Reject::kNoClock;
  }
  uint32_t stamp = 0;
  if (!parse_time(time, stamp)) {
    return Reject::kBadTime;
  }
  if (!valid_nonce(nonce)) {
    return Reject::kBadNonce;
  }
  const uint32_t difference = stamp > now ? stamp - now : now - stamp;
  if (difference > kWindowS) {
    return Reject::kTooOld;
  }
  if (floor_ != 0 && stamp <= floor_) {
    return Reject::kReplayed;
  }
  for (const Entry& entry : entries_) {
    if (entry.nonce[0] != '\0' && strcasecmp(entry.nonce, nonce) == 0) {
      return Reject::kReplayed;
    }
  }
  Entry& slot = entries_[next_];
  if (slot.nonce[0] != '\0' && slot.time > floor_) {
    floor_ = slot.time;
  }
  slot.time = stamp;
  std::snprintf(slot.nonce, sizeof(slot.nonce), "%s", nonce);
  next_ = (next_ + 1) % kRememberedNonces;
  return Reject::kNone;
}

bool build_read_answer(const TagRead& tag, char* out, size_t out_size) {
  // The hex memory is the bulk (up to ~1.9 KB): write it straight into `out`
  // instead of copying it through the JSON document. "memory" is the last
  // member, so it ends right before the closing `"}`.
  const size_t needed = 2 * tag.length + 200 + std::strlen(tag.tag_type) + std::strlen(tag.reader);
  if (out_size < needed) {
    return false;
  }
  JsonDocument doc;
  doc["uid"] = tag.uid;
  doc["tag_type"] = tag.tag_type[0] != '\0' ? tag.tag_type : nullptr;
  doc["container"] = tag.type2 ? "type2" : nullptr;
  doc["block_size"] = 4;
  doc["reader"] = tag.reader;
  doc["memory"] = "";
  // {"uid":...,"memory":""} -> insert the hex before the closing quote.
  const size_t length = serializeJson(doc, out, out_size);
  if (length < 3 || length + 2 * tag.length >= out_size) {
    return false;
  }
  char* tail = out + length - 2;  // the `"}` that closes "memory":""
  if (tail[0] != '"' || tail[1] != '}') {
    return false;
  }
  if (tag.length > 0) {
    to_hex(tag.memory, tag.length, tail);
  }
  std::strcpy(tail + 2 * tag.length, "\"}");
  return true;
}

bool build_error(const char* message, char* out, size_t out_size) {
  JsonDocument doc;
  doc["error"] = message;
  return serialize(doc, out, out_size);
}

bool parse_ota_request(const char* json, size_t length, OtaRequest& out) {
  JsonDocument doc;
  if (json == nullptr || deserializeJson(doc, json, length) != DeserializationError::Ok ||
      !doc.is<JsonObject>()) {
    return false;
  }
  const char* path = doc["path"].as<const char*>();
  const char* sha256 = doc["sha256"].as<const char*>();
  const char* version = doc["version"].as<const char*>();
  if (path == nullptr || sha256 == nullptr || version == nullptr || !doc["size"].is<uint32_t>()) {
    return false;
  }
  const size_t prefix = std::strlen(kOtaPathPrefix);
  const size_t path_length = std::strlen(path);
  if (path_length <= prefix || path_length > kMaxOtaPathBytes ||
      std::strncmp(path, kOtaPathPrefix, prefix) != 0 || std::strstr(path, "..") != nullptr ||
      std::strstr(path, "//") != nullptr || std::strpbrk(path, "?#%\\ ") != nullptr) {
    return false;
  }
  for (const char* p = path; *p != '\0'; ++p) {
    if (*p < 0x21 || *p > 0x7e) {
      return false;
    }
  }
  if (std::strlen(sha256) != 64) {
    return false;
  }
  for (size_t i = 0; i < 64; ++i) {
    if (hex_value(sha256[i]) < 0) {
      return false;
    }
  }
  const uint32_t size = doc["size"].as<uint32_t>();
  if (size == 0 || std::strlen(version) == 0 || std::strlen(version) >= sizeof(out.version)) {
    return false;
  }
  OtaRequest parsed;
  std::memcpy(parsed.path, path, path_length + 1);
  for (size_t i = 0; i < 64; ++i) {
    parsed.sha256[i] = static_cast<char>(std::tolower(static_cast<unsigned char>(sha256[i])));
  }
  parsed.sha256[64] = '\0';
  parsed.size = size;
  std::snprintf(parsed.version, sizeof(parsed.version), "%s", version);
  out = parsed;
  return true;
}

bool parse_write_request(const char* json, size_t length, WriteRequest& out) {
  JsonDocument doc;
  if (json == nullptr || deserializeJson(doc, json, length) != DeserializationError::Ok ||
      !doc.is<JsonObject>()) {
    return false;
  }
  const char* hex = doc["data"].as<const char*>();
  if (hex == nullptr || !doc["start_block"].is<int>()) {
    return false;
  }
  const int start = doc["start_block"].as<int>();
  const size_t digits = std::strlen(hex);
  if (start < 0 || start > 255 || digits == 0 || digits % 8 != 0 || digits / 2 > kMaxWriteBytes) {
    return false;
  }
  const char* uid = doc["expect_uid"].isNull() ? "" : doc["expect_uid"].as<const char*>();
  if (uid == nullptr || std::strlen(uid) >= sizeof(out.expect_uid) || std::strlen(uid) % 2 != 0) {
    return false;
  }
  for (const char* p = uid; *p != '\0'; ++p) {
    if (hex_value(*p) < 0) {
      return false;
    }
  }
  if (from_hex(hex, out.data, sizeof(out.data)) != digits / 2) {
    return false;
  }
  out.length = digits / 2;
  out.start_page = static_cast<uint16_t>(start);
  std::snprintf(out.expect_uid, sizeof(out.expect_uid), "%s", uid);
  for (char* p = out.expect_uid; *p != '\0'; ++p) {
    *p = static_cast<char>(std::toupper(static_cast<unsigned char>(*p)));
  }
  return true;
}

bool build_write_answer(const char* uid, const uint16_t* written, size_t count, char* out,
                        size_t out_size) {
  JsonDocument doc;
  doc["uid"] = uid;
  JsonArray blocks = doc["written_blocks"].to<JsonArray>();
  for (size_t i = 0; i < count; ++i) {
    blocks.add(written[i]);
  }
  return serialize(doc, out, out_size);
}

uint8_t percent(uint32_t done, uint32_t total) {
  if (total == 0) {
    return 0;
  }
  if (done >= total) {
    return 100;
  }
  return static_cast<uint8_t>(static_cast<uint64_t>(done) * 100 / total);
}

}  // namespace api
