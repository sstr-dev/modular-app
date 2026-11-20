// Station display. Built with `STATION_DISPLAY_ST7789`; without it all
// functions do nothing and `begin()` returns false.
#pragma once

#include <cstdint>

#include "backend_core.h"
#include "board.h"
#include "screen_core.h"
#include "wifi_core.h"

namespace display {

// What the screen shows; `update()` redraws only the parts that changed.
struct State {
  bool scale_ok = false;         // HX711 answered with plausible readings
  const char* scale_error = "";  // reason when not ok, e.g. "HX711 not connected"
  bool calibrated = false;       // false: grams mean nothing, show a hint instead
  float grams = 0.0f;
  int32_t raw = 0;
  bool stable = false;    // a load lies on the scale and has settled
  bool settling = false;  // a load lies on the scale but still moves
  bool nfc_ready = false;
  const char* nfc_reader = "";  // e.g. "PN532 v1.6"
  bool tag_present = false;
  const char* tag_uid = "";  // upper-case hex
  wifi::LinkState wifi = wifi::LinkState::kNotConfigured;
  const char* wifi_detail = "";  // IP, failure reason or SSID (see wifi::detail())
  backend::LinkState server = backend::LinkState::kNoUrl;
  const char* server_detail = "";  // e.g. "HTTP 500"
  const char* pairing_code = "";   // 6 digits while pairing
  // Server lookup of the tag on the reader (shown while `scan_uid` == tag_uid).
  backend::ScanState scan_state = backend::ScanState::kNone;
  const char* scan_uid = "";
  const backend::ScanReply* scan = nullptr;
  const char* scan_failure = "";
};

bool begin();
void update(const State& state);

// Backlight on, dimmed, or off (backlight and panel output off; drawing goes
// on, so the screen is current when it wakes).
void set_power(screen::Level level);

}  // namespace display
