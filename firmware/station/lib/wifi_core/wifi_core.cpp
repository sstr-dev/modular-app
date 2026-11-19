#include "wifi_core.h"

#include <cctype>
#include <cstdio>
#include <cstring>

namespace wifi {
namespace {

// Longest accepted argument plus one byte, so an overlong one is detected.
constexpr size_t kTokenBufferBytes = kPskHexBytes + 2;

enum class TokenResult { kNone, kOk, kTooLong, kUnterminatedQuote };

// Reads the next argument from `*cursor` into `out` (NUL-terminated, cut at
// kTokenBufferBytes - 1 bytes; `length` holds the real length).
TokenResult next_token(const char** cursor, char* out, size_t& length) {
  const char* p = *cursor;
  while (*p == ' ') {
    ++p;
  }
  if (*p == '\0') {
    *cursor = p;
    return TokenResult::kNone;
  }
  length = 0;
  const bool quoted = *p == '"';
  if (quoted) {
    ++p;
  }
  bool closed = !quoted;
  while (*p != '\0') {
    char ch = *p;
    if (quoted) {
      if (ch == '"') {
        ++p;
        closed = true;
        break;
      }
      if (ch == '\\' && (p[1] == '"' || p[1] == '\\')) {
        ++p;
        ch = *p;
      }
    } else if (ch == ' ') {
      break;
    }
    if (length < kTokenBufferBytes - 1) {
      out[length] = ch;
    }
    ++length;
    ++p;
  }
  out[length < kTokenBufferBytes - 1 ? length : kTokenBufferBytes - 1] = '\0';
  *cursor = p;
  if (!closed) {
    return TokenResult::kUnterminatedQuote;
  }
  // A closing quote must end the argument ("a"b is not allowed).
  if (quoted && *p != '\0' && *p != ' ') {
    return TokenResult::kUnterminatedQuote;
  }
  return length < kTokenBufferBytes - 1 ? TokenResult::kOk : TokenResult::kTooLong;
}

bool is_hex(const char* text, size_t length) {
  for (size_t i = 0; i < length; ++i) {
    if (std::isxdigit(static_cast<unsigned char>(text[i])) == 0) {
      return false;
    }
  }
  return true;
}

bool valid_password(const char* password, size_t length) {
  if (length == 0) {
    return true;
  }
  if (length == kPskHexBytes) {
    return is_hex(password, length);
  }
  return length >= kMinPassphraseBytes && length <= kMaxPassphraseBytes;
}

}  // namespace

ParseError parse_credentials(const char* args, Credentials& out) {
  if (args == nullptr) {
    return ParseError::kMissingSsid;
  }
  const char* cursor = args;
  char ssid[kTokenBufferBytes];
  char password[kTokenBufferBytes] = "";
  size_t ssid_length = 0;
  size_t password_length = 0;

  TokenResult result = next_token(&cursor, ssid, ssid_length);
  if (result == TokenResult::kNone) {
    return ParseError::kMissingSsid;
  }
  if (result == TokenResult::kUnterminatedQuote) {
    return ParseError::kUnterminatedQuote;
  }
  if (result == TokenResult::kTooLong || ssid_length == 0 || ssid_length > kMaxSsidBytes) {
    return ParseError::kSsidLength;
  }

  result = next_token(&cursor, password, password_length);
  if (result == TokenResult::kUnterminatedQuote) {
    return ParseError::kUnterminatedQuote;
  }
  if (result != TokenResult::kNone) {
    char extra[kTokenBufferBytes];
    size_t extra_length = 0;
    if (next_token(&cursor, extra, extra_length) != TokenResult::kNone) {
      return ParseError::kTooManyArguments;
    }
  }
  if (result == TokenResult::kTooLong ||
      (result == TokenResult::kOk && !valid_password(password, password_length))) {
    return ParseError::kPasswordLength;
  }

  std::memcpy(out.ssid, ssid, ssid_length + 1);
  std::memcpy(out.password, password, password_length + 1);
  return ParseError::kNone;
}

ParseError check_credentials(const char* ssid, const char* password, Credentials& out) {
  const size_t ssid_length = ssid != nullptr ? std::strlen(ssid) : 0;
  if (ssid_length == 0 || ssid_length > kMaxSsidBytes) {
    return ParseError::kSsidLength;
  }
  const size_t password_length = password != nullptr ? std::strlen(password) : 0;
  if (password_length > 0 && !valid_password(password, password_length)) {
    return ParseError::kPasswordLength;
  }
  std::memcpy(out.ssid, ssid, ssid_length + 1);
  std::memcpy(out.password, password_length > 0 ? password : "", password_length + 1);
  return ParseError::kNone;
}

const char* parse_error_text(ParseError error) {
  switch (error) {
    case ParseError::kNone:
      return "";
    case ParseError::kMissingSsid:
      return "usage: w <ssid> [<password>] (quote arguments with spaces)";
    case ParseError::kTooManyArguments:
      return "too many arguments: quote an SSID or password with spaces";
    case ParseError::kUnterminatedQuote:
      return "missing closing quote";
    case ParseError::kSsidLength:
      return "SSID must be 1..32 bytes";
    case ParseError::kPasswordLength:
      return "password must be 8..63 characters or 64 hex digits (none for an open network)";
  }
  return "";
}

bool format_status_line(LinkState state, const char* detail, char* out, size_t out_size) {
  if (out == nullptr || out_size == 0) {
    return false;
  }
  const char* text = detail == nullptr ? "" : detail;
  switch (state) {
    case LinkState::kNotConfigured:
      std::snprintf(out, out_size, "Wi-Fi: not set up");
      break;
    case LinkState::kConnecting:
      std::snprintf(out, out_size, "Wi-Fi: %s...", text);
      break;
    case LinkState::kConnected:
      std::snprintf(out, out_size, "Wi-Fi: %s", text);
      break;
  }
  return true;
}

}  // namespace wifi
