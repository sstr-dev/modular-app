// Spool station bring-up: HX711 scale, NFC reader and display.
//
// Scale: prints up to two lines per second in the Arduino serial plotter
// format ("label:value,..."), so it works with `pio device monitor` and with
// the Arduino IDE 2 serial plotter (115200 baud).
// NFC: prints "# nfc: tag <UID>" when a tag arrives and "# nfc: removed"
// when it is gone (UID as upper-case hex, the format the backend stores).
// Display: weight, raw value, reader and current tag (if configured).
// A spool counts once its weight settles: "# scale: stable <grams> g" is
// printed once per placement, "# scale: cleared" when it is lifted off.
// The scale connection is checked on every reading: "# scale: <status>" is
// printed when the HX711 or the load cell is found or lost.
//
// Serial commands (send with newline):
//   t            tare: empty scale -> new zero point
//   c <grams>    calibrate with a known weight on the scale, e.g. "c 500"
//   p            print the calibration
//   s            serial scale output on/off (e.g. to watch NFC events only)
//   a            auto-tare on/off (zero tracking while the scale is empty)
//   d <seconds>  display timeout: dim after half, off after the full time,
//                0 = always on (default 60); a tag, a weight change, a scale
//                status change or a serial command wake it
//   w            Wi-Fi status
//   w <ssid> [<password>]  store Wi-Fi credentials and connect; quote an
//                argument with spaces ("My Net"), no password = open network
//   w -          remove the stored Wi-Fi credentials
//   u            server status
//   u <url>      server URL, e.g. "u https://farm.example.org" or
//                "u http://192.168.1.10:8000" (https: public CA certificates)
//   u -          remove the server URL
//   u unpair     forget the device token and pair again
// Tare, calibration, the auto-tare switch and the display timeout are stored in flash (NVS) and
// survive a reboot. Auto-tare corrections stay in RAM (no flash wear). Wi-Fi
// credentials have their own NVS namespace; the password is never printed.

#include <Arduino.h>
#include <ArduinoJson.h>
#include <HX711.h>
#include <Preferences.h>
#include <WiFi.h>
#include <esp_arduino_version.h>
#include <esp_idf_version.h>
#include <esp_system.h>

#include "backend_link.h"
#include "local_pin.h"
#include "display.h"
#include "nfc_core.h"
#include "nfc_reader.h"
#include "scale_core.h"
#include "screen_core.h"
#include "station_api.h"
#include "version.h"
#include "wifi_link.h"

namespace {

constexpr size_t kSamples = 5;  // median over 5 readings (~0.5 s at 10 Hz)
// The HX711 delivers a sample every 100 ms at 10 Hz; a longer wait means it is
// missing. Kept short so a missing HX711 does not stall NFC and display.
constexpr uint32_t kReadyTimeoutMs = 300;
constexpr char kPrefsNamespace[] = "scale";
constexpr uint32_t kScaleIntervalMs = 500;
constexpr char kCommands[] =
    "# commands: t | c <grams> | p | s | a | d <seconds> | n | w [<ssid> [<password>] | -] | u "
    "[<url> | - | unpair]";
// Longest serial line: "w " + quoted 32-byte SSID + quoted 64-character
// password with escapes fits.
constexpr unsigned kMaxLineLength = 200;

HX711 hx711;
Preferences prefs;
scale::Calibration cal;
scale::AutoTare auto_tare;
scale::StableWeight stable_weight;
bool auto_tare_on = true;
bool scale_output = true;
scale::Status scale_status = scale::Status::kNotReady;
bool scale_status_reported = false;
bool nfc_ready = false;
nfc::TagPresence tag_presence;
char tag_uid[nfc::kUidTextSize] = "";
display::State screen;
const char* display_name = nullptr;  // e.g. "ST7789 240x280", null without display
screen::IdleTimer idle;

void load_calibration() {
  prefs.begin(kPrefsNamespace, true);
  cal.offset = prefs.getInt("offset", 0);
  cal.factor = prefs.getFloat("factor", 1.0f);
  auto_tare_on = prefs.getBool("auto_tare", true);
  idle.set_timeout(prefs.getUShort("display_s", screen::kDefaultTimeoutS));
  prefs.end();
}

void save_calibration() {
  prefs.begin(kPrefsNamespace, false);
  prefs.putInt("offset", cal.offset);
  prefs.putFloat("factor", cal.factor);
  prefs.putBool("auto_tare", auto_tare_on);
  prefs.putUShort("display_s", idle.timeout_s());
  prefs.end();
}

void print_calibration() {
  Serial.printf("# calibration: offset=%ld factor=%.4f raw/g%s, auto-tare %s\n",
                static_cast<long>(cal.offset), cal.factor,
                scale::is_calibrated(cal) ? "" : " (not calibrated)", auto_tare_on ? "on" : "off");
  Serial.printf("# display timeout: %u s%s\n", static_cast<unsigned>(idle.timeout_s()),
                idle.timeout_s() == 0 ? " (always on)" : "");
}

// Median of kSamples raw readings into `out`; the status tells whether the
// HX711 and the load cell look connected (`out` is only valid with kOk).
scale::Status read_raw(int32_t& out) {
  int32_t samples[kSamples];
  for (size_t i = 0; i < kSamples; ++i) {
    if (!hx711.wait_ready_timeout(kReadyTimeoutMs)) {
      return scale::Status::kNotReady;
    }
    samples[i] = static_cast<int32_t>(hx711.read());
  }
  const scale::Status status = scale::check_samples(samples, kSamples);
  if (status == scale::Status::kOk) {
    out = scale::median(samples, kSamples);
  }
  return status;
}

void handle_wifi_command(const String& line) {
  if (line == "w") {
    wifi::print_status();
    return;
  }
  if (line == "w -") {
    wifi::forget();
    return;
  }
  wifi::Credentials credentials;
  const wifi::ParseError error = wifi::parse_credentials(line.c_str() + 2, credentials);
  if (error != wifi::ParseError::kNone) {
    Serial.printf("# error: %s\n", wifi::parse_error_text(error));
    return;
  }
  if (!wifi::save(credentials)) {
    Serial.println("# error: could not store the Wi-Fi credentials");
  }
}

void handle_server_command(const String& line) {
  if (line == "u") {
    backend::print_status();
    return;
  }
  if (line == "u -") {
    backend::clear_url();
    return;
  }
  if (line == "u unpair") {
    backend::unpair();
    return;
  }
  char url[backend::kMaxUrlBytes + 1];
  const backend::UrlError error = backend::normalize_url(line.c_str() + 2, url, sizeof(url));
  if (error != backend::UrlError::kNone) {
    Serial.printf("# error: %s\n", backend::url_error_text(error));
    return;
  }
  if (!backend::set_url(url)) {
    Serial.println("# error: could not store the server URL");
  }
}

void handle_command(const String& line) {
  int32_t raw = 0;
  if (line == "w" || line.startsWith("w ")) {
    handle_wifi_command(line);
    return;
  }
  if (line == "u" || line.startsWith("u ")) {
    handle_server_command(line);
    return;
  }
  if (line == "p") {
    print_calibration();
    return;
  }
  if (line == "n") {
    char report[96];
    nfc::check(report, sizeof(report));
    Serial.printf("# nfc: %s\n", report);
    return;
  }
  if (line == "s") {
    scale_output = !scale_output;
    Serial.printf("# scale output %s\n", scale_output ? "on" : "off");
    return;
  }
  if (line.startsWith("d ")) {
    const long seconds = line.substring(2).toInt();
    if (seconds < 0 || seconds > screen::kMaxTimeoutS) {
      Serial.printf("# error: display timeout 0..%u s\n",
                    static_cast<unsigned>(screen::kMaxTimeoutS));
      return;
    }
    idle.set_timeout(static_cast<uint16_t>(seconds));
    save_calibration();
    Serial.printf("# display timeout: %ld s%s\n", seconds, seconds == 0 ? " (always on)" : "");
    return;
  }
  if (line == "a") {
    auto_tare_on = !auto_tare_on;
    auto_tare.reset();
    save_calibration();
    Serial.printf("# auto-tare %s\n", auto_tare_on ? "on" : "off");
    return;
  }
  if (line == "t" || line.startsWith("c ")) {
    const scale::Status status = read_raw(raw);
    if (status != scale::Status::kOk) {
      Serial.printf("# error: %s\n", scale::status_text(status));
      return;
    }
  }
  if (line == "t") {
    cal.offset = raw;
    auto_tare.reset();
    stable_weight.reset();
    save_calibration();
    Serial.println("# tared");
    print_calibration();
  } else if (line.startsWith("c ")) {
    const float grams = line.substring(2).toFloat();
    if (scale::calibrate(cal, raw, grams)) {
      auto_tare.reset();
      stable_weight.reset();
      save_calibration();
      Serial.printf("# calibrated with %.1f g\n", grams);
      print_calibration();
    } else {
      Serial.println("# error: tare first, then put a known weight (> 0 g) on the scale");
    }
  } else if (line.length() > 0) {
    Serial.println(kCommands);
  }
}

void poll_serial() {
  static String buffer;
  while (Serial.available() > 0) {
    const char ch = static_cast<char>(Serial.read());
    if (ch == '\n' || ch == '\r') {
      buffer.trim();
      idle.activity(millis());
      handle_command(buffer);
      buffer = "";
    } else if (buffer.length() < kMaxLineLength) {
      buffer += ch;
    }
  }
}

void poll_nfc() {
  if (!nfc_ready) {
    return;
  }
  nfc::Uid uid;
  const bool seen = nfc::poll(uid);
  switch (tag_presence.update(seen, uid)) {
    case nfc::TagPresence::Event::kArrived: {
      idle.activity(millis());
      nfc::format_uid(tag_presence.current(), tag_uid, sizeof(tag_uid));
      backend::submit_scan(tag_uid);
      Serial.printf("# nfc: tag %s (%u bytes)\n", tag_uid,
                    static_cast<unsigned>(tag_presence.current().length));
      break;
    }
    case nfc::TagPresence::Event::kRemoved:
      idle.activity(millis());
      tag_uid[0] = '\0';
      Serial.println("# nfc: removed");
      break;
    case nfc::TagPresence::Event::kNone:
      break;
  }
}

// Reads the scale every kScaleIntervalMs; the result goes to the display and,
// unless switched off with "s", to serial. Connection changes (HX711 or load
// cell plugged in or lost) are always printed once, like NFC events.
void poll_scale() {
  static uint32_t last_read_ms = 0;
  const uint32_t now = millis();
  if (now - last_read_ms < kScaleIntervalMs) {
    return;
  }
  last_read_ms = now;
  int32_t raw = 0;
  const scale::Status status = read_raw(raw);
  if (!scale_status_reported || status != scale_status) {
    Serial.printf("# scale: %s\n", scale::status_text(status));
    scale_status = status;
    scale_status_reported = true;
    idle.activity(now);
  }
  screen.scale_ok = status == scale::Status::kOk;
  screen.scale_error = screen.scale_ok ? "" : scale::status_text(status);
  if (!screen.scale_ok) {
    auto_tare.reset();
    stable_weight.reset();
    screen.stable = false;
    screen.settling = false;
    return;
  }
  int32_t new_offset = 0;
  if (auto_tare_on && auto_tare.update(raw, cal, new_offset)) {
    Serial.printf("# auto-tare: corrected %.1f g drift\n", scale::to_grams(new_offset, cal));
    cal.offset = new_offset;
  }
  screen.raw = raw;
  const float grams = scale::to_grams(raw, cal);
  screen.calibrated = scale::is_calibrated(cal);
  if (!screen.calibrated) {
    // Without a factor the "grams" are raw counts: no settle events, no weight on screen.
    stable_weight.reset();
    screen.stable = false;
    screen.settling = false;
    if (scale_output) {
      Serial.printf("raw:%ld,grams:%.1f\n", static_cast<long>(raw), grams);
    }
    return;
  }
  switch (stable_weight.update(grams)) {
    case scale::StableWeight::Event::kSettled:
      Serial.printf("# scale: stable %.1f g\n", stable_weight.settled_weight());
      break;
    case scale::StableWeight::Event::kCleared:
      Serial.println("# scale: cleared");
      break;
    case scale::StableWeight::Event::kNone:
      break;
  }
  // While steady, show the window average: it does not flicker in the last digit.
  idle.weight(grams, now);  // placing or lifting a spool wakes the display
  screen.grams = stable_weight.stable() ? stable_weight.weight() : grams;
  screen.stable = stable_weight.settled() && stable_weight.stable();
  screen.settling = !screen.stable && grams >= stable_weight.config().min_load_g;
  if (scale_output) {
    Serial.printf("raw:%ld,grams:%.1f\n", static_cast<long>(raw), grams);
  }
}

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

// Hardware and software details for the server's device page; sent only when
// they change (e.g. the HX711 is plugged in or the scale gets calibrated).
void update_inventory() {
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
  doc["chip_revision"] = ESP.getChipRevision();
  doc["cores"] = ESP.getChipCores();
  doc["cpu_mhz"] = ESP.getCpuFreqMHz();
  doc["flash_bytes"] = ESP.getFlashChipSize();
  doc["psram_bytes"] = ESP.getPsramSize();
  doc["heap_bytes"] = ESP.getHeapSize();
  doc["mac"] = WiFi.macAddress();
  char core[16];
  snprintf(core, sizeof(core), "%d.%d.%d", ESP_ARDUINO_VERSION_MAJOR, ESP_ARDUINO_VERSION_MINOR,
           ESP_ARDUINO_VERSION_PATCH);
  doc["arduino_core"] = core;
  doc["esp_idf"] = esp_get_idf_version();
  doc["reset_reason"] = reset_reason_text(esp_reset_reason());
  if (nfc_ready) {
    doc["nfc_reader"] = nfc::reader_info();
    doc["actions"] = "nfc.read";  // served by the local API (station_api.h)
  } else {
    doc["nfc_reader"] = nullptr;
  }
  // Where the server reaches the local API.
  if (WiFi.status() == WL_CONNECTED) {
    doc["ip"] = WiFi.localIP().toString();
    doc["api_port"] = api::kPort;
  }
  if (display_name != nullptr) {
    doc["display"] = display_name;
  } else {
    doc["display"] = nullptr;
  }
  doc["local_pin"] = local_pin::is_set();
  doc["scale"] = scale::status_text(scale_status);
  doc["scale_calibrated"] = scale::is_calibrated(cal);
  char json[backend::kMaxInventoryBytes + 1];
  if (serializeJson(doc, json, sizeof(json)) < sizeof(json) - 1) {
    backend::set_inventory(json);
  }
}

// Rows of the local status page (station_api.h); the texts live in static
// buffers until the next call (loop task only).
size_t status_rows(page::Row* rows, size_t max) {
  static char uptime[24];
  static char heap[24];
  static char rssi[16];
  static char ip[20];
  static char server_url[backend::kMaxUrlBytes + 1];
  static char server_state[48];
  static char weight[24];
  static char mac[20];
  static backend::Snapshot server;
  server = backend::snapshot();
  const uint32_t seconds = millis() / 1000;
  std::snprintf(uptime, sizeof(uptime), "%lu h %02lu min", static_cast<unsigned long>(seconds / 3600),
                static_cast<unsigned long>(seconds / 60 % 60));
  std::snprintf(heap, sizeof(heap), "%lu bytes", static_cast<unsigned long>(ESP.getFreeHeap()));
  const bool connected = WiFi.status() == WL_CONNECTED;
  std::snprintf(rssi, sizeof(rssi), "%d dBm", connected ? WiFi.RSSI() : 0);
  std::snprintf(ip, sizeof(ip), "%s", connected ? WiFi.localIP().toString().c_str() : "-");
  std::snprintf(mac, sizeof(mac), "%s", WiFi.macAddress().c_str());
  backend::url(server_url, sizeof(server_url));
  std::snprintf(server_state, sizeof(server_state), "%s%s%s%s", backend::state_name(server.state),
                server.detail[0] != '\0' ? " (" : "", server.detail,
                server.detail[0] != '\0' ? ")" : "");
  if (!screen.scale_ok) {
    std::snprintf(weight, sizeof(weight), "-");
  } else if (!screen.calibrated) {
    std::snprintf(weight, sizeof(weight), "not calibrated");
  } else {
    std::snprintf(weight, sizeof(weight), "%.0f g%s", screen.grams,
                  screen.stable ? " (stable)" : "");
  }
  const page::Row all[] = {
      {"Station", nullptr},
      {"Firmware", STATION_FIRMWARE_VERSION},
      {"Uptime", uptime},
      {"Free memory", heap},
      {"Last reset", reset_reason_text(esp_reset_reason())},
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
      {"Reader", nfc_ready ? nfc::reader_info() : "not found"},
      {"Tag", tag_uid[0] != '\0' ? tag_uid : "none"},
      {"Scale", nullptr},
      {"Status", scale::status_text(scale_status)},
      {"Weight", weight},
  };
  size_t count = 0;
  for (const page::Row& row : all) {
    if (count == max) {
      break;
    }
    rows[count++] = row;
  }
  return count;
}

void refresh_display() {
  screen.nfc_ready = nfc_ready;
  screen.nfc_reader = nfc::reader_info();
  screen.tag_present = tag_presence.present();
  screen.tag_uid = tag_uid;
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

}  // namespace

void setup() {
  Serial.begin(115200);
  hx711.begin(HX711_DOUT_PIN, HX711_SCK_PIN);
  // The library leaves DT floating on ESP boards. With the pull-up, a missing
  // HX711 keeps DT high and reads as "not connected" instead of random data;
  // the HX711 drives DT push-pull, so the pull-up does not disturb readings.
  pinMode(HX711_DOUT_PIN, INPUT_PULLUP);
  load_calibration();
  Serial.println("# spool station: bring-up (scale, nfc, display)");
  // Board check: N16R8 should report 16 MB flash and ~8 MB PSRAM.
  Serial.printf("# chip: %s, flash: %lu bytes, psram: %lu bytes\n", ESP.getChipModel(),
                static_cast<unsigned long>(ESP.getFlashChipSize()),
                static_cast<unsigned long>(ESP.getPsramSize()));
  print_calibration();
  nfc_ready = nfc::begin();
  Serial.printf("# nfc: %s%s\n", nfc::reader_info(), nfc_ready ? "" : " (disabled)");
  display_name = display::begin() ? "ST7789 240x280" : nullptr;
  Serial.printf("# display: %s\n", display_name != nullptr ? display_name : "none configured");
  wifi::begin();
  local_pin::begin();
  backend::begin();
  station_api::begin(status_rows);
  refresh_display();
  Serial.println(kCommands);
}

void loop() {
  poll_serial();
  wifi::poll();
  poll_nfc();
  station_api::poll();
  poll_scale();
  update_inventory();
  refresh_display();
}
