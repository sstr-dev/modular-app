// Spool station bring-up: HX711 scale, NFC reader and display.
//
// Scale: prints up to two lines per second in the Arduino serial plotter
// format ("label:value,..."), so it works with `pio device monitor` and with
// the Arduino IDE 2 serial plotter (115200 baud).
// NFC: prints "# nfc: tag <UID>" when a tag arrives and "# nfc: removed"
// when it is gone (UID as upper-case hex, the format the backend stores).
// Display: weight, raw value, reader and current tag (if configured).
//
// Serial commands (send with newline):
//   t            tare: empty scale -> new zero point
//   c <grams>    calibrate with a known weight on the scale, e.g. "c 500"
//   p            print the calibration
//   s            serial scale output on/off (e.g. to watch NFC events only)
// Tare and calibration are stored in flash (NVS) and survive a reboot.

#include <Arduino.h>
#include <HX711.h>
#include <Preferences.h>

#include "display.h"
#include "nfc_core.h"
#include "nfc_reader.h"
#include "scale_core.h"

namespace {

constexpr size_t kSamples = 5;  // median over 5 readings (~0.5 s at 10 Hz)
constexpr uint32_t kReadyTimeoutMs = 1000;
constexpr char kPrefsNamespace[] = "scale";
constexpr uint32_t kScaleIntervalMs = 500;
constexpr char kCommands[] = "# commands: t | c <grams> | p | s";

HX711 hx711;
Preferences prefs;
scale::Calibration cal;
bool scale_output = true;
bool nfc_ready = false;
nfc::TagPresence tag_presence;
char tag_uid[nfc::kUidTextSize] = "";
display::State screen;

void load_calibration() {
  prefs.begin(kPrefsNamespace, true);
  cal.offset = prefs.getInt("offset", 0);
  cal.factor = prefs.getFloat("factor", 1.0f);
  prefs.end();
}

void save_calibration() {
  prefs.begin(kPrefsNamespace, false);
  prefs.putInt("offset", cal.offset);
  prefs.putFloat("factor", cal.factor);
  prefs.end();
}

void print_calibration() {
  Serial.printf("# calibration: offset=%ld factor=%.4f raw/g\n", static_cast<long>(cal.offset),
                cal.factor);
}

// Median of kSamples raw readings; false if the HX711 does not answer.
bool read_raw(int32_t& out) {
  int32_t samples[kSamples];
  for (size_t i = 0; i < kSamples; ++i) {
    if (!hx711.wait_ready_timeout(kReadyTimeoutMs)) {
      return false;
    }
    samples[i] = static_cast<int32_t>(hx711.read());
  }
  out = scale::median(samples, kSamples);
  return true;
}

void handle_command(const String& line) {
  int32_t raw = 0;
  if (line == "p") {
    print_calibration();
    return;
  }
  if (line == "s") {
    scale_output = !scale_output;
    Serial.printf("# scale output %s\n", scale_output ? "on" : "off");
    return;
  }
  if (line == "t" || line.startsWith("c ")) {
    if (!read_raw(raw)) {
      Serial.println("# error: HX711 not ready");
      return;
    }
  }
  if (line == "t") {
    cal.offset = raw;
    save_calibration();
    Serial.println("# tared");
    print_calibration();
  } else if (line.startsWith("c ")) {
    const float grams = line.substring(2).toFloat();
    if (scale::calibrate(cal, raw, grams)) {
      save_calibration();
      Serial.printf("# calibrated with %.1f g\n", grams);
      print_calibration();
    } else {
      Serial.println("# error: tare first, then put a known weight (> 0 g) on the scale");
    }
  } else if (line.length() > 0) {
    Serial.println(kCommands);
  }
}

void poll_serial() {
  static String buffer;
  while (Serial.available() > 0) {
    const char ch = static_cast<char>(Serial.read());
    if (ch == '\n' || ch == '\r') {
      buffer.trim();
      handle_command(buffer);
      buffer = "";
    } else if (buffer.length() < 32) {
      buffer += ch;
    }
  }
}

void poll_nfc() {
  if (!nfc_ready) {
    return;
  }
  nfc::Uid uid;
  const bool seen = nfc::poll(uid);
  switch (tag_presence.update(seen, uid)) {
    case nfc::TagPresence::Event::kArrived: {
      nfc::format_uid(tag_presence.current(), tag_uid, sizeof(tag_uid));
      Serial.printf("# nfc: tag %s (%u bytes)\n", tag_uid,
                    static_cast<unsigned>(tag_presence.current().length));
      break;
    }
    case nfc::TagPresence::Event::kRemoved:
      tag_uid[0] = '\0';
      Serial.println("# nfc: removed");
      break;
    case nfc::TagPresence::Event::kNone:
      break;
  }
}

// Reads the scale every kScaleIntervalMs; the result goes to the display and,
// unless switched off with "s", to serial.
void poll_scale() {
  static uint32_t last_read_ms = 0;
  static uint32_t last_error_ms = 0;
  const uint32_t now = millis();
  if (now - last_read_ms < kScaleIntervalMs) {
    return;
  }
  last_read_ms = now;
  int32_t raw = 0;
  screen.scale_ok = read_raw(raw);
  if (!screen.scale_ok) {
    if (scale_output && now - last_error_ms >= 5000) {
      Serial.println("# error: HX711 not ready (check wiring and power)");
      last_error_ms = now;
    }
    return;
  }
  screen.raw = raw;
  screen.grams = scale::to_grams(raw, cal);
  if (scale_output) {
    Serial.printf("raw:%ld,grams:%.1f\n", static_cast<long>(raw), screen.grams);
  }
}

void refresh_display() {
  screen.nfc_ready = nfc_ready;
  screen.nfc_reader = nfc::reader_info();
  screen.tag_present = tag_presence.present();
  screen.tag_uid = tag_uid;
  display::update(screen);
}

}  // namespace

void setup() {
  Serial.begin(115200);
  hx711.begin(HX711_DOUT_PIN, HX711_SCK_PIN);
  load_calibration();
  Serial.println("# spool station: bring-up (scale, nfc, display)");
  // Board check: N16R8 should report 16 MB flash and ~8 MB PSRAM.
  Serial.printf("# chip: %s, flash: %lu bytes, psram: %lu bytes\n", ESP.getChipModel(),
                static_cast<unsigned long>(ESP.getFlashChipSize()),
                static_cast<unsigned long>(ESP.getPsramSize()));
  print_calibration();
  nfc_ready = nfc::begin();
  Serial.printf("# nfc: %s%s\n", nfc::reader_info(), nfc_ready ? "" : " (disabled)");
  Serial.printf("# display: %s\n", display::begin() ? "ST7789 240x280" : "none configured");
  refresh_display();
  Serial.println(kCommands);
}

void loop() {
  poll_serial();
  poll_nfc();
  poll_scale();
  refresh_display();
}
