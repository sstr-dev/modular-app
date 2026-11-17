// Hardware-free scale logic, shared by the firmware and the native tests.
#pragma once

#include <cstddef>
#include <cstdint>

namespace scale {

// Median of `count` readings; robust against single spikes of the HX711.
// Sorts a copy, so `values` stays unchanged. Returns 0 for an empty input.
int32_t median(const int32_t* values, size_t count);

// Health of the HX711 connection, judged from one batch of raw readings.
enum class Status {
  kOk,
  kNotReady,   // DT never went low: no HX711, no power or DT not connected
  kStuck,      // DT stuck low: readings are all 0 / -1 (wiring fault)
  kSaturated,  // ADC at its limit: load cell disconnected or overloaded
};

// Raw HX711 limits (24-bit two's complement).
constexpr int32_t kRawMax = 0x7FFFFF;
constexpr int32_t kRawMin = -0x800000;

// Classifies a batch of raw readings: kStuck or kSaturated when more than half
// of them show that pattern, otherwise kOk. A working HX711 never returns 0 or
// -1 repeatedly (it always has noise) and stays clear of the limits.
// kNotReady is decided by the caller (timeout while waiting for DT).
Status check_samples(const int32_t* values, size_t count);

// Short English text for serial and display, at most 31 characters.
const char* status_text(Status status);

// Linear calibration: grams = (raw - offset) / factor.
struct Calibration {
  int32_t offset = 0;   // raw reading with an empty scale (tare)
  float factor = 1.0f;  // raw units per gram
};

float to_grams(int32_t raw, const Calibration& cal);

// False while the factor is still the default (1 raw unit per gram), i.e. the
// scale has never been calibrated; gram thresholds mean nothing then.
bool is_calibrated(const Calibration& cal);

// Factor from a reading with a known weight on the scale. Returns false and
// leaves `cal` unchanged when the weight is not positive or the reading does
// not differ from the tare offset.
bool calibrate(Calibration& cal, int32_t raw_with_weight, float known_grams);

// Automatic zero tracking: corrects slow drift (temperature, creep) while the
// scale is empty. A run of readings that all lie within +-window_g and vary by
// at most stable_g counts as "empty and steady"; after `readings` of them the
// average becomes the new zero point, unless the drift is below min_drift_g.
// Anything heavier than window_g (a spool) never triggers it.
struct AutoTareConfig {
  float window_g = 10.0f;    // only readings this close to zero count as empty
  float stable_g = 2.0f;     // max spread (max - min) within one run
  float min_drift_g = 0.5f;  // smaller deviations are left alone
  uint8_t readings = 10;     // run length (10 readings = 5 s at 2 per second)
};

class AutoTare {
 public:
  explicit AutoTare(AutoTareConfig config = {}) : config_(config) {}

  // Feeds one valid raw reading. Returns true and sets `new_offset` when the
  // zero point should move; `cal` is not changed here.
  bool update(int32_t raw, const Calibration& cal, int32_t& new_offset);

  // Starts over, e.g. after a manual tare, a calibration or a read error.
  void reset();

 private:
  AutoTareConfig config_;
  uint8_t count_ = 0;
  float min_g_ = 0.0f;
  float max_g_ = 0.0f;
  int64_t sum_raw_ = 0;
};

// Detects a settled load: a spool placed on the scale counts once its readings
// stop moving. `stable()` means the last `readings` values vary by at most
// stable_g; a stable average of at least min_load_g raises kSettled once. The
// same spool settles again only after its weight moved by change_g or more
// (e.g. pressed on, swapped); a reading below min_load_g raises kCleared.
struct StabilityConfig {
  uint8_t readings = 4;      // window (4 readings = 2 s at 2 per second), max 16
  float stable_g = 1.5f;     // max spread (max - min) within the window
  float min_load_g = 20.0f;  // below this the scale counts as empty
  float change_g = 3.0f;     // weight change that starts a new settle
};

class StableWeight {
 public:
  enum class Event { kNone, kSettled, kCleared };
  static constexpr uint8_t kMaxReadings = 16;

  explicit StableWeight(StabilityConfig config = {});

  // Feeds one weight reading in grams.
  Event update(float grams);

  bool stable() const;   // window full and steady (also on an empty scale)
  float weight() const;  // average over the window (meaningful when stable)
  const StabilityConfig& config() const { return config_; }
  bool settled() const { return settled_; }  // a load has settled and is still on
  float settled_weight() const { return settled_g_; }

  // Forgets all readings, e.g. after a tare, a calibration or a read error.
  void reset();

 private:
  StabilityConfig config_;
  float window_[kMaxReadings] = {};
  uint8_t count_ = 0;
  uint8_t next_ = 0;
  bool settled_ = false;
  float settled_g_ = 0.0f;
};

// Filament left on a spool: gross weight minus the empty spool, never negative.
float remaining_grams(float gross_grams, float empty_spool_grams);

// Weight for display: one decimal and " g" ("1234.5 g"); "-- g" when no reading
// is available. Values that round to zero print as "0.0 g", never "-0.0 g".
// Writes "" and returns false if `out` is too small.
bool format_grams(float grams, bool valid, char* out, size_t out_size);

}  // namespace scale
