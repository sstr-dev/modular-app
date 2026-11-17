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

Status check_samples(const int32_t* values, size_t count) {
  if (values == nullptr || count == 0) {
    return Status::kNotReady;
  }
  size_t stuck = 0;
  size_t saturated = 0;
  for (size_t i = 0; i < count; ++i) {
    if (values[i] == 0 || values[i] == -1) {
      ++stuck;
    } else if (values[i] >= kRawMax || values[i] <= kRawMin) {
      ++saturated;
    }
  }
  if (stuck * 2 > count) {
    return Status::kStuck;
  }
  if (saturated * 2 > count) {
    return Status::kSaturated;
  }
  return Status::kOk;
}

const char* status_text(Status status) {
  switch (status) {
    case Status::kOk:
      return "ok";
    case Status::kNotReady:
      return "HX711 not connected";
    case Status::kStuck:
      return "HX711 DT stuck - check wiring";
    case Status::kSaturated:
      return "Load cell missing or overload";
  }
  return "unknown";
}

float to_grams(int32_t raw, const Calibration& cal) {
  if (cal.factor == 0.0f) {
    return 0.0f;
  }
  return static_cast<float>(static_cast<int64_t>(raw) - cal.offset) / cal.factor;
}

bool is_calibrated(const Calibration& cal) { return cal.factor != 0.0f && cal.factor != 1.0f; }

bool AutoTare::update(int32_t raw, const Calibration& cal, int32_t& new_offset) {
  if (!is_calibrated(cal)) {
    reset();
    return false;
  }
  const float grams = to_grams(raw, cal);
  if (std::fabs(grams) > config_.window_g) {
    reset();  // something lies on the scale
    return false;
  }
  if (count_ > 0 && (std::fmax(max_g_, grams) - std::fmin(min_g_, grams) > config_.stable_g)) {
    reset();  // still moving: start a new run with this reading
  }
  if (count_ == 0) {
    min_g_ = grams;
    max_g_ = grams;
  }
  min_g_ = std::fmin(min_g_, grams);
  max_g_ = std::fmax(max_g_, grams);
  sum_raw_ += raw;
  ++count_;
  if (count_ < config_.readings) {
    return false;
  }
  const auto average = static_cast<int32_t>(sum_raw_ / count_);
  reset();
  if (std::fabs(to_grams(average, cal)) < config_.min_drift_g) {
    return false;
  }
  new_offset = average;
  return true;
}

void AutoTare::reset() {
  count_ = 0;
  min_g_ = 0.0f;
  max_g_ = 0.0f;
  sum_raw_ = 0;
}

StableWeight::StableWeight(StabilityConfig config) : config_(config) {
  if (config_.readings == 0) {
    config_.readings = 1;
  } else if (config_.readings > kMaxReadings) {
    config_.readings = kMaxReadings;
  }
}

StableWeight::Event StableWeight::update(float grams) {
  window_[next_] = grams;
  next_ = static_cast<uint8_t>((next_ + 1) % config_.readings);
  if (count_ < config_.readings) {
    ++count_;
  }
  if (grams < config_.min_load_g) {
    if (settled_) {
      settled_ = false;
      return Event::kCleared;
    }
    return Event::kNone;
  }
  if (!stable()) {
    return Event::kNone;
  }
  const float average = weight();
  if (average < config_.min_load_g) {
    return Event::kNone;
  }
  if (settled_ && std::fabs(average - settled_g_) < config_.change_g) {
    return Event::kNone;
  }
  settled_ = true;
  settled_g_ = average;
  return Event::kSettled;
}

bool StableWeight::stable() const {
  if (count_ < config_.readings) {
    return false;
  }
  float low = window_[0];
  float high = window_[0];
  for (uint8_t i = 1; i < count_; ++i) {
    low = std::fmin(low, window_[i]);
    high = std::fmax(high, window_[i]);
  }
  return high - low <= config_.stable_g;
}

float StableWeight::weight() const {
  if (count_ == 0) {
    return 0.0f;
  }
  float sum = 0.0f;
  for (uint8_t i = 0; i < count_; ++i) {
    sum += window_[i];
  }
  return sum / static_cast<float>(count_);
}

void StableWeight::reset() {
  count_ = 0;
  next_ = 0;
  settled_ = false;
  settled_g_ = 0.0f;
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
