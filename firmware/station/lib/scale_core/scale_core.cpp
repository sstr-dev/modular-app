#include "scale_core.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <vector>

namespace scale {

int32_t median(const int32_t* values, size_t count) {
  if (values == nullptr || count == 0) {
    return 0;
  }
  std::vector<int32_t> sorted(values, values + count);
  std::sort(sorted.begin(), sorted.end());
  const size_t mid = count / 2;
  if (count % 2 == 1) {
    return sorted[mid];
  }
  // Average of the two middle values without int32 overflow.
  const int64_t sum = static_cast<int64_t>(sorted[mid - 1]) + sorted[mid];
  return static_cast<int32_t>(sum / 2);
}

float to_grams(int32_t raw, const Calibration& cal) {
  if (cal.factor == 0.0f) {
    return 0.0f;
  }
  return static_cast<float>(static_cast<int64_t>(raw) - cal.offset) / cal.factor;
}

bool calibrate(Calibration& cal, int32_t raw_with_weight, float known_grams) {
  const int64_t delta = static_cast<int64_t>(raw_with_weight) - cal.offset;
  if (known_grams <= 0.0f || delta == 0) {
    return false;
  }
  cal.factor = static_cast<float>(delta) / known_grams;
  return true;
}

float remaining_grams(float gross_grams, float empty_spool_grams) {
  const float rest = gross_grams - empty_spool_grams;
  return rest > 0.0f ? rest : 0.0f;
}

bool format_grams(float grams, bool valid, char* out, size_t out_size) {
  if (out == nullptr || out_size == 0) {
    return false;
  }
  int written = 0;
  if (!valid || std::isnan(grams) || std::isinf(grams)) {
    written = std::snprintf(out, out_size, "-- g");
  } else {
    const float rounded = std::round(grams * 10.0f) / 10.0f;
    written = std::snprintf(out, out_size, "%.1f g", rounded == 0.0f ? 0.0f : rounded);
  }
  if (written < 0 || static_cast<size_t>(written) >= out_size) {
    out[0] = '\0';
    return false;
  }
  return true;
}

}  // namespace scale
