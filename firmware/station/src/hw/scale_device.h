// The station's scale: HX711 median readings every 500 ms, calibration,
// auto-tare and settle detection (lib/scale_core). Calibration and the
// auto-tare switch are stored in NVS (store/settings.h); auto-tare
// corrections stay in RAM (no flash wear).
//
// Serial output: "raw:<n>,grams:<g>" per reading (Arduino serial plotter
// format, switch off with the command `s`), "# scale: <status>" when the
// HX711 or the load cell is found or lost, "# scale: stable <g> g" once per
// placement and "# scale: cleared" when the load is lifted off.
#pragma once

#include <cstdint>

#include "board.h"
#include "scale_core.h"

namespace scale_device {

struct Reading {
  scale::Status status = scale::Status::kNotReady;
  bool status_changed = false;  // this reading found or lost the HX711 / load cell
  bool ok = false;              // plausible readings
  bool calibrated = false;      // false: grams mean nothing
  int32_t raw = 0;
  float grams = 0.0f;     // window average while steady
  bool stable = false;    // a load lies on the scale and has settled
  bool settling = false;  // a load lies on the scale but still moves
};

// Pins and stored calibration.
void begin();

// Reads the scale when the interval is due; true if `reading()` is new.
bool poll(uint32_t now_ms);
const Reading& reading();

// Serial commands. tare(): empty scale -> new zero point; calibrate(): a known
// weight lies on the scale. False with a reason in `error`.
bool tare(const char** error);
bool calibrate(float grams, const char** error);
bool toggle_auto_tare();  // returns the new state
bool toggle_output();     // serial plotter lines on/off; returns the new state
void print_calibration();

const scale::Calibration& calibration();

}  // namespace scale_device
