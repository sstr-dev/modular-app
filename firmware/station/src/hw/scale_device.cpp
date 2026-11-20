#include "hw/scale_device.h"

#include <Arduino.h>
#include <HX711.h>

#include "screen_core.h"
#include "store/settings.h"

namespace scale_device {
namespace {

constexpr size_t kSamples = 5;  // median over 5 readings (~0.5 s at 10 Hz)
// The HX711 delivers a sample every 100 ms at 10 Hz; a longer wait means it is
// missing. Kept short so a missing HX711 does not stall NFC and display.
constexpr uint32_t kReadyTimeoutMs = 300;
constexpr uint32_t kIntervalMs = 500;

HX711 hx711;
scale::Calibration cal;
scale::AutoTare auto_tare;
scale::StableWeight stable_weight;
bool auto_tare_on = true;
bool output = true;
bool status_reported = false;
Reading current;

void save() { store::save_calibration(cal, auto_tare_on); }

// Median of kSamples raw readings into `out`; the status tells whether the
// HX711 and the load cell look connected (`out` is only valid with kOk).
scale::Status read_raw(int32_t& out) {
  int32_t samples[kSamples];
  for (size_t i = 0; i < kSamples; ++i) {
    if (!hx711.wait_ready_timeout(kReadyTimeoutMs)) {
      return scale::Status::kNotReady;
    }
    samples[i] = static_cast<int32_t>(hx711.read());
  }
  const scale::Status status = scale::check_samples(samples, kSamples);
  if (status == scale::Status::kOk) {
    out = scale::median(samples, kSamples);
  }
  return status;
}

void print_line(int32_t raw, float grams) {
  if (output) {
    Serial.printf("raw:%ld,grams:%.1f\n", static_cast<long>(raw), grams);
  }
}

void reset_motion() {
  auto_tare.reset();
  stable_weight.reset();
  current.stable = false;
  current.settling = false;
}

}  // namespace

void begin() {
  hx711.begin(HX711_DOUT_PIN, HX711_SCK_PIN);
  // The library leaves DT floating on ESP boards. With the pull-up, a missing
  // HX711 keeps DT high and reads as "not connected" instead of random data;
  // the HX711 drives DT push-pull, so the pull-up does not disturb readings.
  pinMode(HX711_DOUT_PIN, INPUT_PULLUP);
  const store::ScaleSettings settings = store::load_scale(screen::kDefaultTimeoutS);
  cal = settings.calibration;
  auto_tare_on = settings.auto_tare;
}

bool poll(uint32_t now_ms) {
  static uint32_t last_read_ms = 0;
  if (now_ms - last_read_ms < kIntervalMs) {
    return false;
  }
  last_read_ms = now_ms;
  int32_t raw = 0;
  const scale::Status status = read_raw(raw);
  current.status_changed = !status_reported || status != current.status;
  if (current.status_changed) {
    Serial.printf("# scale: %s\n", scale::status_text(status));
    current.status = status;
    status_reported = true;
  }
  current.ok = status == scale::Status::kOk;
  if (!current.ok) {
    reset_motion();
    return true;
  }
  int32_t new_offset = 0;
  if (auto_tare_on && auto_tare.update(raw, cal, new_offset)) {
    Serial.printf("# auto-tare: corrected %.1f g drift\n", scale::to_grams(new_offset, cal));
    cal.offset = new_offset;
  }
  current.raw = raw;
  const float grams = scale::to_grams(raw, cal);
  current.calibrated = scale::is_calibrated(cal);
  if (!current.calibrated) {
    // Without a factor the "grams" are raw counts: no settle events, no weight on screen.
    stable_weight.reset();
    current.grams = grams;
    current.stable = false;
    current.settling = false;
    print_line(raw, grams);
    return true;
  }
  switch (stable_weight.update(grams)) {
    case scale::StableWeight::Event::kSettled:
      Serial.printf("# scale: stable %.1f g\n", stable_weight.settled_weight());
      break;
    case scale::StableWeight::Event::kCleared:
      Serial.println("# scale: cleared");
      break;
    case scale::StableWeight::Event::kNone:
      break;
  }
  // While steady, show the window average: it does not flicker in the last digit.
  current.grams = stable_weight.stable() ? stable_weight.weight() : grams;
  current.stable = stable_weight.settled() && stable_weight.stable();
  current.settling = !current.stable && grams >= stable_weight.config().min_load_g;
  print_line(raw, grams);
  return true;
}

const Reading& reading() { return current; }

bool tare(const char** error) {
  int32_t raw = 0;
  const scale::Status status = read_raw(raw);
  if (status != scale::Status::kOk) {
    *error = scale::status_text(status);
    return false;
  }
  cal.offset = raw;
  auto_tare.reset();
  stable_weight.reset();
  save();
  return true;
}

bool calibrate(float grams, const char** error) {
  int32_t raw = 0;
  const scale::Status status = read_raw(raw);
  if (status != scale::Status::kOk) {
    *error = scale::status_text(status);
    return false;
  }
  if (!scale::calibrate(cal, raw, grams)) {
    *error = "tare first, then put a known weight (> 0 g) on the scale";
    return false;
  }
  auto_tare.reset();
  stable_weight.reset();
  save();
  return true;
}

bool toggle_auto_tare() {
  auto_tare_on = !auto_tare_on;
  auto_tare.reset();
  save();
  return auto_tare_on;
}

bool toggle_output() {
  output = !output;
  return output;
}

void print_calibration() {
  Serial.printf("# calibration: offset=%ld factor=%.4f raw/g%s, auto-tare %s\n",
                static_cast<long>(cal.offset), cal.factor,
                scale::is_calibrated(cal) ? "" : " (not calibrated)", auto_tare_on ? "on" : "off");
}

const scale::Calibration& calibration() { return cal; }

}  // namespace scale_device
