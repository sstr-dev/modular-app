// Station display. Built with `STATION_DISPLAY_ST7789`; without it all
// functions do nothing and `begin()` returns false.
#pragma once

#include <cstdint>

namespace display {

// What the screen shows; `update()` redraws only the parts that changed.
struct State {
  bool scale_ok = false;  // HX711 answered
  float grams = 0.0f;
  int32_t raw = 0;
  bool nfc_ready = false;
  const char* nfc_reader = "";  // e.g. "PN532 v1.6"
  bool tag_present = false;
  const char* tag_uid = "";  // upper-case hex
};

bool begin();
void update(const State& state);

}  // namespace display
