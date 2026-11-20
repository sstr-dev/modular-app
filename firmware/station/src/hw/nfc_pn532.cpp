// PN532 over I2C (ISO 14443A only: NTAG, MIFARE). Set the module's DIP
// switches to I2C. IRQ and RSTO are not needed: in I2C mode the library polls
// the PN532 ready byte.
#include "board.h"

#if defined(STATION_NFC_PN532)

#include <Adafruit_PN532.h>
#include <Arduino.h>
#include <Wire.h>

#include <cstdio>
#include <cstring>

#include "hw/nfc_reader.h"

namespace nfc {
namespace {

constexpr uint8_t kNoPin = 0xFF;  // IRQ/reset not connected
constexpr uint16_t kPollTimeoutMs = 100;
// Response frames plus the leading I2C ready byte.
// RFConfiguration: 00 00 FF 02 FE D5 33 F8 00
constexpr uint8_t kRfConfigReadBytes = 1 + 9;
// After a reset the PN532 forgets the retry limit and SAM configuration and
// a poll then never finishes; set it up again at most this often.
constexpr uint32_t kRecoveryIntervalMs = 1000;
constexpr uint16_t kRfOffTimeoutMs = 50;
constexpr int kDrainAttempts = 50;  // ~1 ms apart
constexpr uint32_t kBeginRetryMs = 100;
constexpr int kBusClearPulses = 9;
constexpr uint32_t kBusHalfPeriodUs = 5;  // ~100 kHz
constexpr uint32_t kClockStretchWaitMs = 50;

constexpr size_t kNtagUidBytes = 7;
constexpr size_t kClassicUidBytes = 4;
constexpr uint32_t kRetryMs = 50;

Adafruit_PN532 reader(kNoPin, kNoPin, &Wire);
char info[24] = "PN532 (not found)";

bool drop_pending_response(uint8_t frame_bytes);

// Set when a poll got no answer: with the retry limit set at start the PN532
// answers within ~10 ms, tag or not, so silence means it reset itself (seen
// when a tag is activated and the 3.3 V supply sags) and lost its setup.
bool stuck = false;
uint32_t last_recovery_ms = 0;
uint32_t recoveries = 0;

// Aborts a command the PN532 is still working on (an ACK frame from the
// host), so a poll that did not finish does not block the next command.
void abort_command() {
  static const uint8_t kAck[] = {0x00, 0x00, 0xFF, 0x00, 0xFF, 0x00};
  Wire.beginTransmission(static_cast<uint8_t>(PN532_I2C_ADDRESS));
  Wire.write(kAck, sizeof(kAck));
  Wire.endTransmission();
  delay(1);
}

// Switches the RF field off after a poll or a read. With the field on all the
// time the tag on the reader draws power continuously; switched off it rests
// until the next poll (which turns the field on again) and starts from IDLE.
void rf_off() {
  uint8_t command[] = {PN532_COMMAND_RFCONFIGURATION, 0x01, 0x00};
  if (reader.sendCommandCheckAck(command, sizeof(command), kRfOffTimeoutMs)) {
    drop_pending_response(kRfConfigReadBytes);
  } else {
    abort_command();
  }
}

// Selects a tag in the field (the field stays on for reading; call rf_off()
// when done).
bool select(Uid& uid) {
  uint8_t command[] = {PN532_COMMAND_INLISTPASSIVETARGET, 1, PN532_MIFARE_ISO14443A};
  if (!reader.sendCommandCheckAck(command, sizeof(command), kPollTimeoutMs)) {
    abort_command();
    stuck = true;
    return false;
  }
  stuck = false;
  uint8_t length = 0;
  if (!reader.readDetectedPassiveTargetID(uid.bytes, &length)) {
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
bool read_pages(size_t first, size_t count, uint8_t* out, void*) {
  for (size_t i = 0; i < count; ++i) {
    if (!reader.ntag2xx_ReadPage(static_cast<uint8_t>(first + i), out + i * kPageBytes)) {
      return false;
    }
  }
  return true;
}

// ntag2xx_WritePage() takes a non-const buffer.
bool write_page(size_t page, const uint8_t* data, void*) {
  uint8_t buffer[kPageBytes];
  std::memcpy(buffer, data, sizeof(buffer));
  return reader.ntag2xx_WritePage(static_cast<uint8_t>(page), buffer);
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
bool drop_pending_response(uint8_t frame_bytes) {
  for (int attempt = 0; attempt < kDrainAttempts; ++attempt) {
    const bool ready = Wire.requestFrom(static_cast<uint8_t>(PN532_I2C_ADDRESS), frame_bytes) > 0 &&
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

// I2C bus clear (NXP UM10204, 3.1.16). A reset of the ESP alone (reset
// button, USB flashing, a restart in the wrong moment) does not reset the
// PN532: cut off in the middle of a byte it keeps SDA low and the bus stays
// blocked until it is power-cycled. Up to nine clock pulses let it shift out
// the rest of the byte, a STOP then frees the bus. Call before Wire.begin().
// Returns false if the bus is still blocked.
bool clear_bus() {
  pinMode(NFC_I2C_SDA_PIN, INPUT_PULLUP);
  pinMode(NFC_I2C_SCL_PIN, INPUT_PULLUP);
  delayMicroseconds(kBusHalfPeriodUs);
  // SCL held low: the PN532 stretches the clock while busy; give it time.
  const uint32_t start = millis();
  while (digitalRead(NFC_I2C_SCL_PIN) == LOW && millis() - start < kClockStretchWaitMs) {
    delay(1);
  }
  if (digitalRead(NFC_I2C_SDA_PIN) == HIGH && digitalRead(NFC_I2C_SCL_PIN) == HIGH) {
    return true;  // bus free
  }
  Serial.printf("# nfc: I2C bus blocked (SDA %s, SCL %s) - clearing it\n",
                digitalRead(NFC_I2C_SDA_PIN) == HIGH ? "high" : "low",
                digitalRead(NFC_I2C_SCL_PIN) == HIGH ? "high" : "low");
  pinMode(NFC_I2C_SCL_PIN, OUTPUT_OPEN_DRAIN);
  digitalWrite(NFC_I2C_SCL_PIN, HIGH);
  for (int pulse = 0; pulse < kBusClearPulses && digitalRead(NFC_I2C_SDA_PIN) == LOW; ++pulse) {
    digitalWrite(NFC_I2C_SCL_PIN, LOW);
    delayMicroseconds(kBusHalfPeriodUs);
    digitalWrite(NFC_I2C_SCL_PIN, HIGH);
    delayMicroseconds(kBusHalfPeriodUs);
  }
  // STOP condition: SDA low -> high while SCL is high.
  pinMode(NFC_I2C_SDA_PIN, OUTPUT_OPEN_DRAIN);
  digitalWrite(NFC_I2C_SDA_PIN, LOW);
  delayMicroseconds(kBusHalfPeriodUs);
  digitalWrite(NFC_I2C_SCL_PIN, HIGH);
  delayMicroseconds(kBusHalfPeriodUs);
  digitalWrite(NFC_I2C_SDA_PIN, HIGH);
  delayMicroseconds(kBusHalfPeriodUs);
  pinMode(NFC_I2C_SDA_PIN, INPUT_PULLUP);
  pinMode(NFC_I2C_SCL_PIN, INPUT_PULLUP);
  delayMicroseconds(kBusHalfPeriodUs);
  const bool free = digitalRead(NFC_I2C_SDA_PIN) == HIGH && digitalRead(NFC_I2C_SCL_PIN) == HIGH;
  if (free) {
    Serial.println("# nfc: I2C bus free again");
  } else {
    Serial.printf("# nfc: I2C bus still blocked (SDA %s, SCL %s); power-cycle the reader\n",
                  digitalRead(NFC_I2C_SDA_PIN) == HIGH ? "high" : "low",
                  digitalRead(NFC_I2C_SCL_PIN) == HIGH ? "high" : "low");
  }
  return free;
}

// One start: bus clear, wake-up, firmware version, SAM configuration.
bool start_reader() {
  Wire.end();  // pins back to GPIO for the bus clear (no-op before the first start)
  clear_bus();
  Wire.setPins(NFC_I2C_SDA_PIN, NFC_I2C_SCL_PIN);
  if (!reader.begin()) {
    return false;
  }
  // A response the PN532 still held from before the ESP reset would be read
  // instead of the next ACK; drop it.
  drop_pending_response(kRfConfigReadBytes);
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
  return reader.setPassiveActivationRetries(0x01) && drop_pending_response(kRfConfigReadBytes);
}

}  // namespace

bool begin(int attempts) {
  for (int attempt = 1; attempt <= attempts; ++attempt) {
    if (start_reader()) {
      return true;
    }
    delay(kBeginRetryMs);
  }
  return false;
}

const char* reader_info() { return info; }

uint32_t recovery_count() { return recoveries; }

// The PN532 lost its setup (see `stuck`): set it up again.
void recover() {
  last_recovery_ms = millis();
  ++recoveries;
  const bool ok = begin(1);
  // The first few and then every 10th, so a steady problem does not flood the log.
  if (recoveries <= 3 || recoveries % 10 == 0) {
    Serial.printf(
        "# nfc: reader reset itself - set up again (%s, %lu times; check its power supply)\n",
        ok ? "ok" : "failed", static_cast<unsigned long>(recoveries));
  }
  stuck = !ok;
}

bool poll(Uid& uid) {
  if (stuck && millis() - last_recovery_ms >= kRecoveryIntervalMs) {
    recover();
  }
  const bool found = select(uid);
  rf_off();
  return found;
}

// Diagnostics (serial `n raw` / `n field`): own frame transport, so ACK and
// response can be timed separately.
namespace diag {

bool ready() {
  if (Wire.requestFrom(static_cast<uint8_t>(PN532_I2C_ADDRESS), static_cast<uint8_t>(1)) < 1) {
    return false;
  }
  return (Wire.read() & PN532_I2C_READY) != 0;
}

int32_t wait_ready(uint32_t timeout_ms) {
  const uint32_t start = millis();
  while (millis() - start < timeout_ms) {
    if (ready()) {
      return static_cast<int32_t>(millis() - start);
    }
    delay(1);
  }
  return -1;
}

void send(const uint8_t* data, uint8_t length) {
  uint8_t sum = 0xD4;
  Wire.beginTransmission(static_cast<uint8_t>(PN532_I2C_ADDRESS));
  const uint8_t len = length + 1;
  const uint8_t header[] = {0x00, 0x00, 0xFF, len, static_cast<uint8_t>(~len + 1), 0xD4};
  Wire.write(header, sizeof(header));
  for (uint8_t i = 0; i < length; ++i) {
    Wire.write(data[i]);
    sum += data[i];
  }
  Wire.write(static_cast<uint8_t>(~sum + 1));
  Wire.write(static_cast<uint8_t>(0x00));
  Wire.endTransmission();
}

size_t read(uint8_t* out, uint8_t length) {
  const size_t got = Wire.requestFrom(static_cast<uint8_t>(PN532_I2C_ADDRESS), length);
  for (size_t i = 0; i < got; ++i) {
    out[i] = static_cast<uint8_t>(Wire.read());
  }
  return got;
}

void hex(const uint8_t* data, size_t length, char* out, size_t out_size) {
  out[0] = '\0';
  for (size_t i = 0; i < length && 3 * i + 3 < out_size; ++i) {
    std::snprintf(out + 3 * i, 4, "%02X ", data[i]);
  }
}

// One command: "ack <ms> <bytes> | resp <ms> <bytes>".
void command(const uint8_t* data, uint8_t length, uint32_t timeout_ms, char* out, size_t out_size) {
  send(data, length);
  uint8_t ack[7] = {};
  uint8_t response[22] = {};
  char ack_hex[24];
  char response_hex[70];
  const int32_t ack_ms = wait_ready(100);
  if (ack_ms >= 0) {
    read(ack, sizeof(ack));
  }
  hex(ack, sizeof(ack), ack_hex, sizeof(ack_hex));
  const int32_t response_ms = wait_ready(timeout_ms);
  if (response_ms >= 0) {
    read(response, sizeof(response));
  }
  hex(response, sizeof(response), response_hex, sizeof(response_hex));
  std::snprintf(out, out_size, "ack %ld ms [%s] resp %ld ms [%s]", static_cast<long>(ack_ms),
                ack_hex, static_cast<long>(response_ms), response_hex);
}

}  // namespace diag

void check(char* out, size_t out_size) {
  const uint32_t version = reader.getFirmwareVersion();
  Uid uid;
  const bool tag = version != 0 && select(uid);
  rf_off();
  char text[kUidTextSize] = "";
  if (tag) {
    format_uid(uid, text, sizeof(text));
  }
  std::snprintf(out, out_size, "reader %s, %s%s", version != 0 ? "answers" : "does not answer",
                tag ? "tag " : "no tag", text);
}

void check_raw(char* out, size_t out_size) {
  const uint8_t list[] = {0x4A, 0x01, 0x00};
  diag::command(list, sizeof(list), 1000, out, out_size);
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
      rf_off();
      delay(kRetryMs);
      continue;
    }
    seen = true;
    if (out.uid.length == kClassicUidBytes) {
      // MIFARE Classic: the memory needs keys; the UID identifies the tag.
      std::snprintf(out.tag_type, sizeof(out.tag_type), "MIFARE Classic");
      rf_off();
      return true;
    }
    if (out.uid.length != kNtagUidBytes) {
      std::snprintf(out.tag_type, sizeof(out.tag_type), "ISO 14443A");
      rf_off();
      return true;
    }
    out.type2 = true;
    const bool read = read_type2(read_pages, nullptr, out, failed_page);
    rf_off();
    if (read) {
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

bool write_tag(const char* expect_uid, size_t start_page, const uint8_t* data, size_t length,
               uint32_t wait_ms, char* uid, size_t uid_size, uint16_t* written,
               size_t& written_count, const char** error) {
  static char message[64];
  written_count = 0;
  uid[0] = '\0';
  const uint32_t start = millis();
  bool seen = false;
  WriteResult result = WriteResult::kReadFailed;
  size_t failed_page = start_page;
  // As in read_tag(): a tag that is just being placed may answer the
  // selection but not the reads or writes; writing again only touches the
  // pages that still differ.
  do {
    Uid found;
    if (!select(found)) {
      rf_off();
      delay(kRetryMs);
      continue;
    }
    seen = true;
    format_uid(found, uid, uid_size);
    if (expect_uid[0] != '\0' && std::strcmp(uid, expect_uid) != 0) {
      rf_off();
      std::snprintf(message, sizeof(message), "A different tag is on the reader (%s)", uid);
      *error = message;
      return false;
    }
    if (found.length != kNtagUidBytes) {
      rf_off();
      *error = "Only NTAG / Ultralight tags can be written";
      return false;
    }
    uint8_t header[kPageBytes * 4];
    if (!read_pages(0, 4, header, nullptr)) {
      rf_off();
      check_reader();
      delay(kRetryMs * 4);
      continue;
    }
    size_t count = 0;
    // A retry appends the pages it writes to those of earlier attempts.
    result =
        write_type2(read_pages, write_page, nullptr, header, data, length, start_page,
                    written + written_count, kMaxWrittenPages - written_count, count, failed_page);
    rf_off();
    written_count += count;
    if (result == WriteResult::kOk) {
      return true;
    }
    if (result != WriteResult::kReadFailed && result != WriteResult::kWriteFailed) {
      *error = write_result_text(result);  // retrying does not help
      return false;
    }
    check_reader();
    delay(kRetryMs * 4);
  } while (millis() - start < wait_ms);
  if (!seen) {
    *error = "No tag on the reader";
  } else {
    std::snprintf(message, sizeof(message), "%s (page %u)", write_result_text(result),
                  static_cast<unsigned>(failed_page));
    *error = message;
  }
  return false;
}

}  // namespace nfc

#endif  // STATION_NFC_PN532
