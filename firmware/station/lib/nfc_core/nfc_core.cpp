#include "nfc_core.h"

#include <cstdio>
#include <cstring>

namespace nfc {
namespace {

constexpr uint8_t kNullTlv = 0x00;
constexpr uint8_t kNdefTlv = 0x03;
constexpr uint8_t kTerminatorTlv = 0xFE;
constexpr uint8_t kLongLength = 0xFF;
constexpr size_t kType2DataOffset = 16;
constexpr size_t kChunkPages = 4;
constexpr size_t kHeaderBytes = 16;  // pages 0-3: UID, lock bytes, CC
constexpr uint8_t kCapabilityMagic = 0xE1;

}  // namespace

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

const char* ntag_name(uint8_t cc_size) {
  switch (cc_size) {
    case 0x12:
      return "NTAG213";
    case 0x3E:
      return "NTAG215";
    case 0x6D:
      return "NTAG216";
    default:
      return "NTAG / Ultralight";
  }
}

bool read_type2(PageReader read, void* context, TagMemory& out, size_t& failed_page) {
  if (!read(0, kChunkPages, out.bytes, context)) {
    failed_page = 0;
    return false;
  }
  out.length = kHeaderBytes;
  const bool formatted = out.bytes[12] == kCapabilityMagic;
  std::snprintf(out.tag_type, sizeof(out.tag_type), "%s",
                formatted ? ntag_name(out.bytes[14]) : "NTAG / Ultralight");
  if (!formatted) {
    return true;  // no NDEF area to read; the server reports it
  }
  size_t total = kHeaderBytes + static_cast<size_t>(out.bytes[14]) * 8;
  if (total > kMaxTagBytes) {
    total = kMaxTagBytes;
  }
  size_t needed = 0;
  while (out.length < total && (needed == 0 || out.length < needed)) {
    const size_t page = out.length / kPageBytes;
    size_t pages = (total - out.length) / kPageBytes;
    if (pages > kChunkPages) {
      pages = kChunkPages;
    }
    if (!read(page, pages, out.bytes + out.length, context)) {
      failed_page = page;
      return false;
    }
    out.length += pages * kPageBytes;
    needed = type2_read_length(out.bytes, out.length, total);
  }
  return true;
}

WriteResult write_type2(PageReader read, PageWriter write, void* context, const uint8_t* header,
                        const uint8_t* data, size_t length, size_t start_page, uint16_t* written,
                        size_t written_max, size_t& written_count, size_t& failed_page) {
  written_count = 0;
  failed_page = start_page;
  if (header[12] != kCapabilityMagic) {
    return WriteResult::kNotFormatted;
  }
  constexpr size_t kFirstDataPage = kHeaderBytes / kPageBytes;  // page 4
  const size_t data_pages = static_cast<size_t>(header[14]) * 8 / kPageBytes;
  const size_t pages = length / kPageBytes;
  if (length == 0 || length % kPageBytes != 0 || start_page < kFirstDataPage ||
      start_page + pages > kFirstDataPage + data_pages) {
    return WriteResult::kOutOfRange;
  }
  uint8_t current[kChunkPages * kPageBytes];
  for (size_t index = 0; index < pages; index += kChunkPages) {
    const size_t page = start_page + index;
    if (!read(page, kChunkPages, current, context)) {
      failed_page = page;
      return WriteResult::kReadFailed;
    }
    for (size_t offset = 0; offset < kChunkPages && index + offset < pages; ++offset) {
      const uint8_t* wanted = data + (index + offset) * kPageBytes;
      if (std::memcmp(current + offset * kPageBytes, wanted, kPageBytes) == 0) {
        continue;
      }
      const size_t target = page + offset;
      failed_page = target;
      if (!write(target, wanted, context)) {
        return WriteResult::kWriteFailed;
      }
      uint8_t check[kChunkPages * kPageBytes];
      if (!read(target, kChunkPages, check, context)) {
        return WriteResult::kReadFailed;
      }
      if (std::memcmp(check, wanted, kPageBytes) != 0) {
        return WriteResult::kVerifyFailed;
      }
      if (written_count < written_max) {
        written[written_count++] = static_cast<uint16_t>(target);
      }
    }
  }
  return WriteResult::kOk;
}

const char* write_result_text(WriteResult result) {
  switch (result) {
    case WriteResult::kOk:
      return "ok";
    case WriteResult::kNotFormatted:
      return "The tag is not NDEF formatted";
    case WriteResult::kOutOfRange:
      return "The data does not fit the tag's data area";
    case WriteResult::kReadFailed:
      return "Reading the tag failed; keep it on the reader";
    case WriteResult::kWriteFailed:
      return "Writing the tag failed; keep it on the reader";
    case WriteResult::kVerifyFailed:
      return "The tag did not keep the data (locked?)";
  }
  return "";
}

}  // namespace nfc
