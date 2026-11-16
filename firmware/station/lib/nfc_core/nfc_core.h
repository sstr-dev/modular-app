// Hardware-free NFC logic, shared by the firmware and the native tests.
#pragma once

#include <cstddef>
#include <cstdint>

namespace nfc {

constexpr size_t kMaxUidBytes = 10;                    // ISO 14443A: 4, 7 or 10 bytes
constexpr size_t kUidTextSize = kMaxUidBytes * 2 + 1;  // hex digits + NUL

struct Uid {
  uint8_t bytes[kMaxUidBytes] = {};
  size_t length = 0;
};

bool same_uid(const Uid& a, const Uid& b);

// Upper-case hex without separators ("04A1B2C3"), the format the backend
// stores (`normalize_uid`). Returns false (and writes "") when `out` is too
// small or the UID is empty or too long.
bool format_uid(const Uid& uid, char* out, size_t out_size);

// Turns raw poll results into "tag arrived" / "tag removed" events, so a tag
// lying on the reader is reported once. A tag counts as removed after
// `misses_to_remove` polls in a row without it (single missed reads happen).
class TagPresence {
 public:
  enum class Event { kNone, kArrived, kRemoved };

  explicit TagPresence(uint8_t misses_to_remove = 3) : misses_to_remove_(misses_to_remove) {}

  // `seen` = a tag answered this poll; `uid` is only read when `seen`.
  Event update(bool seen, const Uid& uid);

  bool present() const { return present_; }
  const Uid& current() const { return current_; }

 private:
  uint8_t misses_to_remove_;
  uint8_t misses_ = 0;
  bool present_ = false;
  Uid current_;
};

}  // namespace nfc
