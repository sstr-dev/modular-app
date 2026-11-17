// Hardware-free display power logic, shared by the firmware and the native
// tests: dims and then switches the screen off after a period without activity.
#pragma once

#include <cstdint>

namespace screen {

enum class Level { kOn, kDim, kOff };

constexpr uint16_t kDefaultTimeoutS = 60;
constexpr uint16_t kMaxTimeoutS = 3600;
constexpr float kWeightWakeG = 5.0f;  // weight change that counts as activity

// Tracks the last activity. With a timeout of T seconds the screen dims after
// T/2 and goes off after T; 0 keeps it on. Times are millis() values; the
// unsigned arithmetic survives the 49-day wrap-around.
class IdleTimer {
 public:
  explicit IdleTimer(uint16_t timeout_s = kDefaultTimeoutS) { set_timeout(timeout_s); }

  // Clamped to kMaxTimeoutS. Does not count as activity.
  void set_timeout(uint16_t timeout_s);
  uint16_t timeout_s() const { return timeout_s_; }

  // Something happened (tag, button, status change, serial command).
  void activity(uint32_t now_ms);

  // Feeds the current weight; a change of kWeightWakeG or more since the last
  // weight activity counts as activity. Returns true if it did.
  bool weight(float grams, uint32_t now_ms);

  Level level(uint32_t now_ms) const;

 private:
  uint16_t timeout_s_ = kDefaultTimeoutS;
  uint32_t last_activity_ms_ = 0;
  bool has_weight_ = false;
  float weight_ref_g_ = 0.0f;
};

}  // namespace screen
