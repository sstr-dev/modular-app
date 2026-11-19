#include "api_core.h"

#include <ArduinoJson.h>

#include <cctype>
#include <cstdio>
#include <cstring>

namespace api {
namespace {

constexpr size_t kMinNonceBytes = 8;
constexpr size_t kMaxTimeDigits = 10;
constexpr uint8_t kNullTlv = 0x00;
constexpr uint8_t kNdefTlv = 0x03;
constexpr uint8_t kTerminatorTlv = 0xFE;
constexpr uint8_t kLongLength = 0xFF;
constexpr size_t kType2DataOffset = 16;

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

size_t type2_read_length(const uint8_t* memory, size_t have, size_t total) {
  size_t position = kType2DataOffset;
  while (position < have) {
    const uint8_t kind = memory[position];
    if (kind == kNullTlv) {
      ++position;
      continue;
    }
    if (kind == kTerminatorTlv) {
      return position + 1 < total ? position + 1 : total;
    }
    if (position + 1 >= have) {
      return 0;
    }
    size_t header = 2;
    size_t length = memory[position + 1];
    if (length == kLongLength) {
      if (position + 3 >= have) {
        return 0;
      }
      header = 4;
      length = static_cast<size_t>(memory[position + 2]) << 8 | memory[position + 3];
    }
    const size_t end = position + header + length;
    if (kind == kNdefTlv) {
      return end + 1 < total ? end + 1 : total;
    }
    position = end;
  }
  return position >= total ? total : 0;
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

}  // namespace api
