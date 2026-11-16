#include "nfc_core.h"

#include <cstring>

namespace nfc {

bool same_uid(const Uid& a, const Uid& b) {
  return a.length == b.length && std::memcmp(a.bytes, b.bytes, a.length) == 0;
}

bool format_uid(const Uid& uid, char* out, size_t out_size) {
  static const char kHex[] = "0123456789ABCDEF";
  if (out == nullptr || out_size == 0) {
    return false;
  }
  out[0] = '\0';
  if (uid.length == 0 || uid.length > kMaxUidBytes || out_size < uid.length * 2 + 1) {
    return false;
  }
  for (size_t i = 0; i < uid.length; ++i) {
    out[i * 2] = kHex[uid.bytes[i] >> 4];
    out[i * 2 + 1] = kHex[uid.bytes[i] & 0x0F];
  }
  out[uid.length * 2] = '\0';
  return true;
}

TagPresence::Event TagPresence::update(bool seen, const Uid& uid) {
  if (seen) {
    misses_ = 0;
    if (present_ && same_uid(current_, uid)) {
      return Event::kNone;
    }
    // New tag, or swapped for another one faster than the removal delay.
    current_ = uid;
    present_ = true;
    return Event::kArrived;
  }
  if (!present_) {
    return Event::kNone;
  }
  if (++misses_ < misses_to_remove_) {
    return Event::kNone;
  }
  present_ = false;
  misses_ = 0;
  return Event::kRemoved;
}

}  // namespace nfc
