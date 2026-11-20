#include "app/serial_commands.h"

#include <Arduino.h>

#include "app/ui.h"
#include "hw/nfc_reader.h"
#include "hw/scale_device.h"
#include "net/backend.h"
#include "net/wifi.h"
#include "screen_core.h"

namespace serial_commands {
namespace {

constexpr char kCommands[] =
    "# commands: t | c <grams> | p | s | a | d <seconds> | n [raw | reset] | w [<ssid> "
    "[<password>] | -] "
    "| u "
    "[<url> | - | unpair]";
// Longest line: "w " + quoted 32-byte SSID + quoted 64-character password
// with escapes fits.
constexpr unsigned kMaxLineLength = 200;

void wifi_command(const String& line) {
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

void server_command(const String& line) {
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

void display_command(const String& line) {
  const long seconds = line.substring(2).toInt();
  if (seconds < 0 || seconds > screen::kMaxTimeoutS) {
    Serial.printf("# error: display timeout 0..%u s\n",
                  static_cast<unsigned>(screen::kMaxTimeoutS));
    return;
  }
  ui::set_timeout_s(static_cast<uint16_t>(seconds));
  Serial.printf("# display timeout: %ld s%s\n", seconds, seconds == 0 ? " (always on)" : "");
}

void print_calibration() {
  scale_device::print_calibration();
  ui::print_timeout();
}

void run(const String& line) {
  const char* error = "";
  if (line == "w" || line.startsWith("w ")) {
    wifi_command(line);
  } else if (line == "u" || line.startsWith("u ")) {
    server_command(line);
  } else if (line == "p") {
    print_calibration();
  } else if (line == "n raw") {
    char report[200];
    nfc::check_raw(report, sizeof(report));
    Serial.printf("# nfc: %s\n", report);
  } else if (line == "n reset") {
    Serial.printf("# nfc: reader set up again: %s\n", nfc::begin(1) ? "ok" : "failed");
  } else if (line == "n") {
    char report[160];
    nfc::check(report, sizeof(report));
    Serial.printf("# nfc: %s\n", report);
  } else if (line == "s") {
    Serial.printf("# scale output %s\n", scale_device::toggle_output() ? "on" : "off");
  } else if (line.startsWith("d ")) {
    display_command(line);
  } else if (line == "a") {
    Serial.printf("# auto-tare %s\n", scale_device::toggle_auto_tare() ? "on" : "off");
  } else if (line == "t") {
    if (scale_device::tare(&error)) {
      Serial.println("# tared");
      print_calibration();
    } else {
      Serial.printf("# error: %s\n", error);
    }
  } else if (line.startsWith("c ")) {
    const float grams = line.substring(2).toFloat();
    if (scale_device::calibrate(grams, &error)) {
      Serial.printf("# calibrated with %.1f g\n", grams);
      print_calibration();
    } else {
      Serial.printf("# error: %s\n", error);
    }
  } else if (line.length() > 0) {
    print_help();
  }
}

}  // namespace

void print_help() { Serial.println(kCommands); }

void poll() {
  static String buffer;
  while (Serial.available() > 0) {
    const char ch = static_cast<char>(Serial.read());
    if (ch == '\n' || ch == '\r') {
      buffer.trim();
      ui::wake();
      run(buffer);
      buffer = "";
    } else if (buffer.length() < kMaxLineLength) {
      buffer += ch;
    }
  }
}

}  // namespace serial_commands
