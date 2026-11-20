#include "hw/tag_watch.h"

#include <Arduino.h>

namespace tag_watch {
namespace {

constexpr uint32_t kRetryMs = 10000;
// Poll the reader at most this often (each poll switches the RF field on
// briefly); a tag counts as removed after 3 polls without it (~1.5 s).
constexpr uint32_t kPollIntervalMs = 500;

bool reader_ready = false;
uint32_t last_try_ms = 0;
nfc::TagPresence presence;
char current_uid[nfc::kUidTextSize] = "";

}  // namespace

bool begin() {
  reader_ready = nfc::begin();
  last_try_ms = millis();
  Serial.printf("# nfc: %s%s\n", nfc::reader_info(),
                reader_ready             ? ""
                : nfc::kReaderConfigured ? " (retrying every 10 s)"
                                         : " (disabled)");
  return reader_ready;
}

bool ready() { return reader_ready; }

// A reader that did not answer at boot (still blocked from before a reset,
// powered later) is started again now and then.
void retry_start() {
  if (!nfc::kReaderConfigured || millis() - last_try_ms < kRetryMs) {
    return;
  }
  last_try_ms = millis();
  reader_ready = nfc::begin(1);  // one try: keeps the loop responsive
  if (reader_ready) {
    Serial.printf("# nfc: %s found\n", nfc::reader_info());
  }
}

nfc::TagPresence::Event poll() {
  if (!reader_ready) {
    retry_start();
    return nfc::TagPresence::Event::kNone;
  }
  static uint32_t last_poll_ms = 0;
  if (millis() - last_poll_ms < kPollIntervalMs) {
    return nfc::TagPresence::Event::kNone;
  }
  last_poll_ms = millis();
  nfc::Uid uid;
  const bool seen = nfc::poll(uid);
  const nfc::TagPresence::Event event = presence.update(seen, uid);
  switch (event) {
    case nfc::TagPresence::Event::kArrived:
      nfc::format_uid(presence.current(), current_uid, sizeof(current_uid));
      Serial.printf("# nfc: tag %s (%u bytes)\n", current_uid,
                    static_cast<unsigned>(presence.current().length));
      break;
    case nfc::TagPresence::Event::kRemoved:
      current_uid[0] = '\0';
      Serial.println("# nfc: removed");
      break;
    case nfc::TagPresence::Event::kNone:
      break;
  }
  return event;
}

bool present() { return presence.present(); }

const char* uid() { return current_uid; }

}  // namespace tag_watch
