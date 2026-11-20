// Spool station: HX711 scale, NFC reader, display, Wi-Fi, server connection
// and local web page. This file only wires the parts together; see the
// README "Layout" for where each part lives.
//
//   hw/     scale, NFC reader, display (pins: board.h)
//   net/    Wi-Fi, server connection (own task), OTA, HTTP client
//   web/    local page and signed API (port 80, loop task)
//   app/    display state, inventory, status page, serial commands
//   store/  everything kept in NVS
//   lib/    hardware-free logic shared with the native tests

#include <Arduino.h>

#include "app/inventory.h"
#include "app/serial_commands.h"
#include "app/status_page.h"
#include "app/ui.h"
#include "hw/scale_device.h"
#include "hw/tag_watch.h"
#include "net/backend.h"
#include "net/wifi.h"
#include "version.h"
#include "web/local_pin.h"
#include "web/server.h"

namespace {

void poll_tags() {
  if (backend::updating()) {
    return;  // keep the I2C bus quiet while the flash is written
  }
  switch (tag_watch::poll()) {
    case nfc::TagPresence::Event::kArrived:
      ui::wake();
      // Look it up on the server: spool/profile for the display, and the scan
      // appears in the server's live scan list.
      backend::submit_scan(tag_watch::uid());
      break;
    case nfc::TagPresence::Event::kRemoved:
      ui::wake();
      break;
    case nfc::TagPresence::Event::kNone:
      break;
  }
}

// After an update: restart here, between two NFC polls, so the reader is
// never cut off in the middle of an I2C transfer.
void restart_if_updated() {
  if (!backend::restart_due()) {
    return;
  }
  ui::refresh();  // show "restarting"
  delay(1500);
  Serial.println("# ota: restarting into the new firmware");
  Serial.flush();
  ESP.restart();
}

void poll_scale() {
  if (scale_device::poll(millis())) {
    ui::on_scale(scale_device::reading());
  }
}

}  // namespace

void setup() {
  Serial.begin(115200);
  scale_device::begin();
  Serial.println("# spool station: bring-up (scale, nfc, display)");
  Serial.printf("# firmware: %s\n", kFirmwareMarker);
  // Board check: N16R8 should report 16 MB flash and ~8 MB PSRAM.
  Serial.printf("# chip: %s, flash: %lu bytes, psram: %lu bytes\n", ESP.getChipModel(),
                static_cast<unsigned long>(ESP.getFlashChipSize()),
                static_cast<unsigned long>(ESP.getPsramSize()));
  scale_device::print_calibration();
  tag_watch::begin();
  ui::begin();
  ui::print_timeout();
  wifi::begin();
  local_pin::begin();
  backend::begin();
  web::begin(status_page::rows);
  ui::refresh();
  serial_commands::print_help();
}

void loop() {
  serial_commands::poll();
  wifi::poll();
  poll_tags();
  web::poll();
  poll_scale();
  inventory::update();
  ui::refresh();
  restart_if_updated();
}
