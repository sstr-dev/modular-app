// Hardware-free scale logic, shared by the firmware and the native tests.
#pragma once

#include <cstddef>
#include <cstdint>

namespace scale {

// Median of `count` readings; robust against single spikes of the HX711.
// Sorts a copy, so `values` stays unchanged. Returns 0 for an empty input.
int32_t median(const int32_t* values, size_t count);

// Linear calibration: grams = (raw - offset) / factor.
struct Calibration {
  int32_t offset = 0;   // raw reading with an empty scale (tare)
  float factor = 1.0f;  // raw units per gram
};

float to_grams(int32_t raw, const Calibration& cal);

// Factor from a reading with a known weight on the scale. Returns false and
// leaves `cal` unchanged when the weight is not positive or the reading does
// not differ from the tare offset.
bool calibrate(Calibration& cal, int32_t raw_with_weight, float known_grams);

// Filament left on a spool: gross weight minus the empty spool, never negative.
float remaining_grams(float gross_grams, float empty_spool_grams);

// Weight for display: one decimal and " g" ("1234.5 g"); "-- g" when no reading
// is available. Values that round to zero print as "0.0 g", never "-0.0 g".
// Writes "" and returns false if `out` is too small.
bool format_grams(float grams, bool valid, char* out, size_t out_size);

}  // namespace scale
