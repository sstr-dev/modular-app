// Everything the station keeps across restarts, in NVS (partition `nvs`).
// One namespace per area; names and keys must not change, or a firmware
// update loses the stored values:
//
//   scale     offset, factor, auto_tare, display_s
//   wifi      ssid, pass
//   backend   url, token, cmdkey
//   localpin  salt, hash, iter
//
// The values survive `pio run -t upload` and over-the-air updates and are
// lost on a full flash erase. NVS is not encrypted: never print secrets.
#pragma once

#include <cstddef>
#include <cstdint>

#include "backend_core.h"
#include "scale_core.h"
#include "wifi_core.h"

namespace store {

struct ScaleSettings {
  scale::Calibration calibration;
  bool auto_tare = true;
  uint16_t display_timeout_s = 0;
};

// Missing values get the defaults (display timeout: `default_display_s`).
ScaleSettings load_scale(uint16_t default_display_s);
// Each writes only its own keys.
bool save_calibration(const scale::Calibration& calibration, bool auto_tare);
bool save_display_timeout(uint16_t seconds);

// False if no credentials are stored.
bool load_wifi(wifi::Credentials& out);
bool save_wifi(const wifi::Credentials& credentials);
void clear_wifi();

enum class BackendValue { kUrl, kToken, kCommandKey };
// "" when not stored.
void load_backend(BackendValue value, char* out, size_t out_size);
// "" removes the value.
bool save_backend(BackendValue value, const char* text);

// False if no PIN hash is stored.
bool load_pin(backend::PinHash& out);
bool save_pin(const backend::PinHash& pin);
void clear_pin();

}  // namespace store
