// Build without a display (no STATION_DISPLAY_* flag in the board file).
#include "hw/display.h"

#if !defined(STATION_DISPLAY_ST7789)

namespace display {

bool begin() { return false; }

void update(const State&) {}

void set_power(screen::Level) {}

}  // namespace display

#endif
