#include "app/status_page.h"

#include <Arduino.h>
#include <WiFi.h>

#include <cstdio>

#include "app/inventory.h"
#include "hw/scale_device.h"
#include "hw/tag_watch.h"
#include "net/backend.h"
#include "net/wifi.h"
#include "version.h"
#include "web/local_pin.h"

namespace status_page {

size_t rows(page::Row* out, size_t max) {
  static char uptime[24];
  static char heap[24];
  static char rssi[16];
  static char ip[20];
  static char server_url[backend::kMaxUrlBytes + 1];
  static char server_state[48];
  static char weight[24];
  static char mac[20];
  static char nfc_resets[12];
  static backend::Snapshot server;
  server = backend::snapshot();
  const uint32_t seconds = millis() / 1000;
  std::snprintf(uptime, sizeof(uptime), "%lu h %02lu min",
                static_cast<unsigned long>(seconds / 3600),
                static_cast<unsigned long>(seconds / 60 % 60));
  std::snprintf(heap, sizeof(heap), "%lu bytes", static_cast<unsigned long>(ESP.getFreeHeap()));
  const bool connected = WiFi.status() == WL_CONNECTED;
  std::snprintf(rssi, sizeof(rssi), "%d dBm", connected ? WiFi.RSSI() : 0);
  std::snprintf(ip, sizeof(ip), "%s", connected ? WiFi.localIP().toString().c_str() : "-");
  std::snprintf(mac, sizeof(mac), "%s", WiFi.macAddress().c_str());
  std::snprintf(nfc_resets, sizeof(nfc_resets), "%lu",
                static_cast<unsigned long>(nfc::recovery_count()));
  backend::url(server_url, sizeof(server_url));
  std::snprintf(server_state, sizeof(server_state), "%s%s%s%s", backend::state_name(server.state),
                server.detail[0] != '\0' ? " (" : "", server.detail,
                server.detail[0] != '\0' ? ")" : "");
  const scale_device::Reading& scale = scale_device::reading();
  if (!scale.ok) {
    std::snprintf(weight, sizeof(weight), "-");
  } else if (!scale.calibrated) {
    std::snprintf(weight, sizeof(weight), "not calibrated");
  } else {
    std::snprintf(weight, sizeof(weight), "%.0f g%s", scale.grams, scale.stable ? " (stable)" : "");
  }
  const page::Row all[] = {
      {"Station", nullptr},
      {"Firmware", STATION_FIRMWARE_VERSION},
      {"Uptime", uptime},
      {"Free memory", heap},
      {"Last reset", inventory::reset_reason_text(esp_reset_reason())},
      {"Wi-Fi", nullptr},
      {"Network", wifi::ssid()[0] != '\0' ? wifi::ssid() : "not set up"},
      {"IP address", ip},
      {"Signal", connected ? rssi : "-"},
      {"MAC", mac},
      {"Server", nullptr},
      {"URL", server_url[0] != '\0' ? server_url : "not set up"},
      {"State", server_state},
      {"Pairing code", server.state == backend::LinkState::kPairing ? server.code : "-"},
      {"Settings PIN", local_pin::is_set() ? "set" : "not set"},
      {"NFC", nullptr},
      {"Reader", tag_watch::ready() ? nfc::reader_info() : "not found"},
      {"Reader resets", nfc_resets},
      {"Tag", tag_watch::uid()[0] != '\0' ? tag_watch::uid() : "none"},
      {"Scale", nullptr},
      {"Status", scale::status_text(scale.status)},
      {"Weight", weight},
  };
  size_t count = 0;
  for (const page::Row& row : all) {
    if (count == max) {
      break;
    }
    out[count++] = row;
  }
  return count;
}

}  // namespace status_page
