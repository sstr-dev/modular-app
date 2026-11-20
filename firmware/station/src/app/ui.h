// What the display shows and when it sleeps: collects scale, NFC, Wi-Fi and
// server state into display::State, dims/turns off the display after the
// timeout (stored in NVS, command `d`) and wakes it on activity.
#pragma once

#include <cstdint>

#include "hw/scale_device.h"

namespace ui {

// Starts the display; false if none is configured.
bool begin();
// "ST7789 240x280", or null without display.
const char* display_name();

// Activity: a tag, a serial command, a scale status change.
void wake();
// A new scale reading (wakes on status changes and weight changes).
void on_scale(const scale_device::Reading& reading);

uint16_t timeout_s();
bool set_timeout_s(uint16_t seconds);  // stores it
void print_timeout();

// Redraws what changed; call from loop().
void refresh();

}  // namespace ui
