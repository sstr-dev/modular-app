// PN532 over I2C (ISO 14443A only: NTAG, MIFARE). Set the module's DIP
// switches to I2C. IRQ and RSTO are not needed: in I2C mode the library polls
// the PN532 ready byte.
#if defined(STATION_NFC_PN532)

#include <Adafruit_PN532.h>
#include <Arduino.h>
#include <Wire.h>

#include "nfc_reader.h"

namespace nfc {
namespace {

constexpr uint8_t kNoPin = 0xFF;  // IRQ/reset not connected
constexpr uint16_t kPollTimeoutMs = 100;
// RFConfiguration response frame: 00 00 FF 02 FE D5 33 F8 00, plus the leading
// I2C ready byte.
constexpr uint8_t kRfConfigReadBytes = 1 + 9;
constexpr int kDrainAttempts = 50;  // ~1 ms apart

Adafruit_PN532 reader(kNoPin, kNoPin, &Wire);
char info[24] = "PN532 (not found)";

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

bool poll(Uid& uid) {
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

}  // namespace nfc

#endif  // STATION_NFC_PN532
