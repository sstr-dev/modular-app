#include "app/ui.h"

#include <Arduino.h>

#include "hw/display.h"
#include "hw/tag_watch.h"
#include "net/backend.h"
#include "net/wifi.h"
#include "screen_core.h"
#include "store/settings.h"

namespace ui {
namespace {

display::State screen;
screen::IdleTimer idle;
const char* name = nullptr;

}  // namespace

bool begin() {
  idle.set_timeout(store::load_scale(screen::kDefaultTimeoutS).display_timeout_s);
  name = display::begin() ? "ST7789 240x280" : nullptr;
  Serial.printf("# display: %s\n", name != nullptr ? name : "none configured");
  return name != nullptr;
}

const char* display_name() { return name; }

void wake() { idle.activity(millis()); }

void on_scale(const scale_device::Reading& reading) {
  const uint32_t now = millis();
  if (reading.status_changed) {
    idle.activity(now);
  }
  screen.scale_ok = reading.ok;
  screen.scale_error = reading.ok ? "" : scale::status_text(reading.status);
  screen.stable = reading.stable;
  screen.settling = reading.settling;
  if (!reading.ok) {
    return;
  }
  screen.raw = reading.raw;
  screen.calibrated = reading.calibrated;
  if (reading.calibrated) {
    idle.weight(reading.grams, now);  // placing or lifting a spool wakes the display
    screen.grams = reading.grams;
  }
}

uint16_t timeout_s() { return idle.timeout_s(); }

bool set_timeout_s(uint16_t seconds) {
  idle.set_timeout(seconds);
  return store::save_display_timeout(idle.timeout_s());
}

void print_timeout() {
  Serial.printf("# display timeout: %u s%s\n", static_cast<unsigned>(idle.timeout_s()),
                idle.timeout_s() == 0 ? " (always on)" : "");
}

void refresh() {
  screen.nfc_ready = tag_watch::ready();
  screen.nfc_reader = nfc::reader_info();
  screen.tag_present = tag_watch::present();
  screen.tag_uid = tag_watch::uid();
  screen.wifi = wifi::state();
  screen.wifi_detail = wifi::detail();
  // Copied: the strings must stay valid while the display compares them.
  static backend::Snapshot server;
  server = backend::snapshot();
  screen.server = server.state;
  screen.server_detail = server.detail;
  screen.pairing_code = server.code;
  screen.scan_state = server.scan_state;
  screen.scan_uid = server.scan_uid;
  screen.scan = &server.scan;
  screen.scan_failure = server.scan_failure;
  display::update(screen);
  display::set_power(idle.level(millis()));
}

}  // namespace ui
