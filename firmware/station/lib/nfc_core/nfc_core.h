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

// NFC Forum Type 2 tags (NTAG21x, Ultralight) -------------------------------

constexpr size_t kPageBytes = 4;
constexpr size_t kMaxTagBytes = 231 * kPageBytes;  // NTAG216: pages 0-230

// A tag on the reader: its UID and, for Type 2 tags, the memory from page 0.
struct TagMemory {
  Uid uid;
  char tag_type[24] = "";  // "NTAG215", "MIFARE Classic", ...
  bool type2 = false;      // NTAG / Ultralight (NFC Forum Type 2 layout)
  size_t length = 0;       // bytes read from page 0; 0 = only the UID
  uint8_t bytes[kMaxTagBytes] = {};
};

// How many bytes of a Type 2 memory read from page 0 are needed: up to the
// end of the NDEF message TLV and the byte after it, at most `total`. 0 while
// `have` bytes do not tell yet (read on).
size_t type2_read_length(const uint8_t* memory, size_t have, size_t total);

// Name for the data area size byte of the capability container (page 3).
const char* ntag_name(uint8_t cc_size);

// Reads `count` pages starting at `first` into `out` (count * 4 bytes);
// false if the tag did not answer. Supplied by the reader driver.
using PageReader = bool (*)(size_t first, size_t count, uint8_t* out, void* context);

// Reads a selected Type 2 tag into `out` (uid and type2 set by the caller):
// pages 0-3, then, if it has a capability container, up to the end of the
// NDEF message in chunks of 4 pages. `failed_page` tells where it stopped.
bool read_type2(PageReader read, void* context, TagMemory& out, size_t& failed_page);

// Writes one page (4 bytes); false if the tag did not accept it.
using PageWriter = bool (*)(size_t page, const uint8_t* data, void* context);

enum class WriteResult {
  kOk,
  kNotFormatted,  // no capability container: no data area to write into
  kOutOfRange,    // the data would leave the NDEF data area
  kReadFailed,
  kWriteFailed,
  kVerifyFailed,  // the tag did not keep a page (locked?)
};

// Writes `data` (whole pages) from `start_page` on a Type 2 tag whose pages
// 0-3 are `header`: only into the NDEF data area of its capability container
// (never the CC, lock or configuration pages), only pages that differ, each
// read back. `written` gets the page numbers (up to `written_max`);
// `failed_page` tells where it stopped.
WriteResult write_type2(PageReader read, PageWriter write, void* context, const uint8_t* header,
                        const uint8_t* data, size_t length, size_t start_page, uint16_t* written,
                        size_t written_max, size_t& written_count, size_t& failed_page);

// Short English reason for the API answer.
const char* write_result_text(WriteResult result);

}  // namespace nfc
