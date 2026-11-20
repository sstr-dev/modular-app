#include "app/inventory.h"

#include <Arduino.h>
#include <ArduinoJson.h>
#include <WiFi.h>
#include <esp_arduino_version.h>
#include <esp_idf_version.h>
#include <esp_ota_ops.h>

#include <cstdio>

#include "api_core.h"
#include "app/ui.h"
#include "hw/scale_device.h"
#include "hw/tag_watch.h"
#include "net/backend.h"
#include "version.h"
#include "web/local_pin.h"

namespace inventory {

const char* reset_reason_text(esp_reset_reason_t reason) {
  switch (reason) {
    case ESP_RST_POWERON:
      return "power on";
    case ESP_RST_EXT:
      return "reset pin";
    case ESP_RST_SW:
      return "software";
    case ESP_RST_PANIC:
      return "crash";
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT:
      return "watchdog";
    case ESP_RST_DEEPSLEEP:
      return "deep sleep";
    case ESP_RST_BROWNOUT:
      return "brownout";
    case ESP_RST_USB:
      return "USB";
    default:
      return "other";
  }
}

void update() {
  static uint32_t last_ms = 0;
  const uint32_t now = millis();
  if (last_ms != 0 && now - last_ms < 5000) {
    return;
  }
  last_ms = now;
  JsonDocument doc;
  doc["firmware"] = STATION_FIRMWARE_VERSION;
  doc["build"] = __DATE__ " " __TIME__;
#ifdef ARDUINO_BOARD
  doc["board"] = ARDUINO_BOARD;
#endif
  doc["chip"] = ESP.getChipModel();
  doc["chip_target"] = CONFIG_IDF_TARGET;  // matches the server's firmware files
  doc["chip_revision"] = ESP.getChipRevision();
  doc["cores"] = ESP.getChipCores();
  doc["cpu_mhz"] = ESP.getCpuFreqMHz();
  doc["flash_bytes"] = ESP.getFlashChipSize();
  doc["psram_bytes"] = ESP.getPsramSize();
  doc["heap_bytes"] = ESP.getHeapSize();
  doc["mac"] = WiFi.macAddress();
  char core[16];
  std::snprintf(core, sizeof(core), "%d.%d.%d", ESP_ARDUINO_VERSION_MAJOR,
                ESP_ARDUINO_VERSION_MINOR, ESP_ARDUINO_VERSION_PATCH);
  doc["arduino_core"] = core;
  doc["esp_idf"] = esp_get_idf_version();
  doc["reset_reason"] = reset_reason_text(esp_reset_reason());
  // Served by the local API (web/api_routes.cpp).
  if (tag_watch::ready()) {
    doc["nfc_reader"] = nfc::reader_info();
    doc["nfc_resets"] = nfc::recovery_count();
    doc["actions"] = "nfc.read,nfc.write,ota";
  } else {
    doc["nfc_reader"] = nullptr;
    doc["actions"] = "ota";
  }
  const esp_partition_t* running = esp_ota_get_running_partition();
  if (running != nullptr) {
    doc["app_slot"] = running->label;
  }
  // Where the server reaches the local API.
  if (WiFi.status() == WL_CONNECTED) {
    doc["ip"] = WiFi.localIP().toString();
    doc["api_port"] = api::kPort;
  }
  if (ui::display_name() != nullptr) {
    doc["display"] = ui::display_name();
  } else {
    doc["display"] = nullptr;
  }
  doc["local_pin"] = local_pin::is_set();
  doc["scale"] = scale::status_text(scale_device::reading().status);
  doc["scale_calibrated"] = scale::is_calibrated(scale_device::calibration());
  char json[backend::kMaxInventoryBytes + 1];
  if (serializeJson(doc, json, sizeof(json)) < sizeof(json) - 1) {
    backend::set_inventory(json);
  }
}

}  // namespace inventory
