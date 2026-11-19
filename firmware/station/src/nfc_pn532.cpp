// PN532 over I2C (ISO 14443A only: NTAG, MIFARE). Set the module's DIP
// switches to I2C. IRQ and RSTO are not needed: in I2C mode the library polls
// the PN532 ready byte.
#if defined(STATION_NFC_PN532)

#include <Adafruit_PN532.h>
#include <Arduino.h>
#include <Wire.h>

#include <cstdio>
#include <cstring>

#include "api_core.h"
#include "nfc_reader.h"

namespace nfc {
namespace {

constexpr uint8_t kNoPin = 0xFF;  // IRQ/reset not connected
constexpr uint16_t kPollTimeoutMs = 100;
// RFConfiguration response frame: 00 00 FF 02 FE D5 33 F8 00, plus the leading
// I2C ready byte.
constexpr uint8_t kRfConfigReadBytes = 1 + 9;
constexpr int kDrainAttempts = 50;  // ~1 ms apart

constexpr size_t kPageBytes = 4;
constexpr size_t kChunkPages = 4;
constexpr size_t kNtagUidBytes = 7;
constexpr size_t kClassicUidBytes = 4;
constexpr uint8_t kCapabilityMagic = 0xE1;
constexpr size_t kHeaderBytes = 16;  // pages 0-3: UID, lock bytes, CC
constexpr uint32_t kRetryMs = 50;

Adafruit_PN532 reader(kNoPin, kNoPin, &Wire);
char info[24] = "PN532 (not found)";

bool select(Uid& uid) {
  uint8_t length = 0;
  if (!reader.readPassiveTargetID(PN532_MIFARE_ISO14443A, uid.bytes, &length, kPollTimeoutMs)) {
    return false;
  }
  if (length == 0 || length > kMaxUidBytes) {
    return false;
  }
  uid.length = length;
  return true;
}

// One page per command: ntag2xx_ReadPage() addresses target 1. Its
// inDataExchange() would use the target number that only inListPassiveTarget()
// sets in Adafruit PN532 1.3.4 (readPassiveTargetID() leaves it at 0, the
// PN532 then rejects the exchange).
bool read_pages(size_t first, size_t count, uint8_t* out) {
  for (size_t page = first; page < first + count; ++page) {
    if (!reader.ntag2xx_ReadPage(static_cast<uint8_t>(page), out + page * kPageBytes)) {
      return false;
    }
  }
  return true;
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

// Reads the selected NTAG; `failed_page` tells where it stopped.
bool read_ntag(TagMemory& out, size_t& failed_page) {
  if (!read_pages(0, kChunkPages, out.bytes)) {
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
    if (!read_pages(page, pages, out.bytes)) {
      failed_page = page;
      return false;
    }
    out.length += pages * kPageBytes;
    needed = api::type2_read_length(out.bytes, out.length, total);
  }
  return true;
}

// After a failed command: restart the reader if it no longer answers.
void check_reader() {
  if (reader.getFirmwareVersion() != 0) {
    return;
  }
  Serial.println("# nfc: reader stopped answering - restarting it");
  if (!begin()) {
    Serial.println("# nfc: restart failed (power-cycle the station)");
  }
}

// setPassiveActivationRetries() of Adafruit PN532 1.3.4 waits for the ACK but
// never reads the response frame. The PN532 then answers no further command
// (observed: SAMConfig and GetFirmwareVersion fail, and after an ESP reset the
// module holds SCL low until it is power-cycled). Reads the pending frame.
bool drop_pending_response() {
  for (int attempt = 0; attempt < kDrainAttempts; ++attempt) {
    const bool ready =
        Wire.requestFrom(static_cast<uint8_t>(PN532_I2C_ADDRESS), kRfConfigReadBytes) > 0 &&
        (Wire.read() & PN532_I2C_READY) != 0;
    while (Wire.available() > 0) {
      Wire.read();
    }
    if (ready) {
      return true;
    }
    delay(1);
  }
  return false;
}

}  // namespace

bool begin() {
  Wire.setPins(NFC_I2C_SDA_PIN, NFC_I2C_SCL_PIN);
  if (!reader.begin()) {
    return false;
  }
  const uint32_t version = reader.getFirmwareVersion();
  if (version == 0) {
    return false;
  }
  // Bits 24-31: chip (0x32), 16-23: firmware major, 8-15: minor.
  snprintf(info, sizeof(info), "PN5%02lX v%lu.%lu", static_cast<unsigned long>(version >> 24),
           static_cast<unsigned long>((version >> 16) & 0xFF),
           static_cast<unsigned long>((version >> 8) & 0xFF));
  if (!reader.SAMConfig()) {
    return false;
  }
  // Give up after one activation attempt instead of waiting for a card, so a
  // poll without a tag returns quickly.
  return reader.setPassiveActivationRetries(0x01) && drop_pending_response();
}

const char* reader_info() { return info; }

bool poll(Uid& uid) { return select(uid); }

void check(char* out, size_t out_size) {
  const uint32_t version = reader.getFirmwareVersion();
  Uid uid;
  const bool tag = version != 0 && select(uid);
  char text[kUidTextSize] = "";
  if (tag) {
    format_uid(uid, text, sizeof(text));
  }
  std::snprintf(out, out_size, "reader %s, %s%s", version != 0 ? "answers" : "does not answer",
                tag ? "tag " : "no tag", text);
}

bool read_tag(TagMemory& out, uint32_t wait_ms, const char** error) {
  static char message[64];
  const uint32_t start = millis();
  bool seen = false;
  size_t failed_page = 0;
  // A tag that is just being placed may answer the selection but not the
  // reads: select and read again until it works or the time is up.
  do {
    out = TagMemory{};
    if (!select(out.uid)) {
      delay(kRetryMs);
      continue;
    }
    seen = true;
    if (out.uid.length == kClassicUidBytes) {
      // MIFARE Classic: the memory needs keys; the UID identifies the tag.
      std::snprintf(out.tag_type, sizeof(out.tag_type), "MIFARE Classic");
      return true;
    }
    if (out.uid.length != kNtagUidBytes) {
      std::snprintf(out.tag_type, sizeof(out.tag_type), "ISO 14443A");
      return true;
    }
    out.type2 = true;
    if (read_ntag(out, failed_page)) {
      return true;
    }
    check_reader();
    delay(kRetryMs * 4);
  } while (millis() - start < wait_ms);
  if (!seen) {
    *error = "No tag on the reader";
  } else {
    std::snprintf(message, sizeof(message), "Reading page %u failed; keep the tag on the reader",
                  static_cast<unsigned>(failed_page));
    *error = message;
  }
  return false;
}

}  // namespace nfc

#endif  // STATION_NFC_PN532
