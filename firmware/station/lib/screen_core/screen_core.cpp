#include "screen_core.h"

#include <cmath>

namespace screen {

void IdleTimer::set_timeout(uint16_t timeout_s) {
  timeout_s_ = timeout_s > kMaxTimeoutS ? kMaxTimeoutS : timeout_s;
}

void IdleTimer::activity(uint32_t now_ms) { last_activity_ms_ = now_ms; }

bool IdleTimer::weight(float grams, uint32_t now_ms) {
  if (!has_weight_) {
    has_weight_ = true;
    weight_ref_g_ = grams;
    return false;
  }
  if (std::fabs(grams - weight_ref_g_) < kWeightWakeG) {
    return false;
  }
  weight_ref_g_ = grams;
  activity(now_ms);
  return true;
}

Level IdleTimer::level(uint32_t now_ms) const {
  if (timeout_s_ == 0) {
    return Level::kOn;
  }
  const uint32_t idle_ms = now_ms - last_activity_ms_;
  const uint32_t off_ms = static_cast<uint32_t>(timeout_s_) * 1000U;
  if (idle_ms >= off_ms) {
    return Level::kOff;
  }
  if (idle_ms >= off_ms / 2) {
    return Level::kDim;
  }
  return Level::kOn;
}

}  // namespace screen
