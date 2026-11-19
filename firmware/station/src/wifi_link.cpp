#include "wifi_link.h"

#include <Arduino.h>
#include <Preferences.h>
#include <WiFi.h>

#include <atomic>
#include <cstdio>
#include <cstring>

namespace wifi {
namespace {

constexpr char kPrefsNamespace[] = "wifi";
constexpr char kHostname[] = "spool-station";

Credentials stored;
bool configured = false;
wl_status_t reported_status = WL_IDLE_STATUS;
uint8_t reported_reason = 0;
LinkState link_state = LinkState::kNotConfigured;
char detail_text[kMaxSsidBytes + 1] = "";  // IP, reason name or SSID
// Set by the Wi-Fi event task, read in loop().
std::atomic<uint8_t> disconnect_reason{0};

void on_disconnected(arduino_event_id_t, arduino_event_info_t info) {
  const uint8_t reason = info.wifi_sta_disconnected.reason;
  // The core disconnects itself before every retry; keep the real cause
  // (e.g. NO_AP_FOUND, AUTH_FAIL) instead of "leaving".
  if (reason == WIFI_REASON_ASSOC_LEAVE || reason == WIFI_REASON_STA_LEAVING) {
    return;
  }
  disconnect_reason.store(reason);
}

void connect() {
  disconnect_reason.store(0);
  reported_status = WL_IDLE_STATUS;
  reported_reason = 0;
  WiFi.disconnect();
  WiFi.begin(stored.ssid, stored.password[0] == '\0' ? nullptr : stored.password);
  Serial.printf("# wifi: connecting to \"%s\"\n", stored.ssid);
}

}  // namespace

void begin() {
  // Credentials are kept in our own namespace only, not also by the driver.
  WiFi.persistent(false);
  WiFi.setHostname(kHostname);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.onEvent(on_disconnected, ARDUINO_EVENT_WIFI_STA_DISCONNECTED);

  Preferences prefs;
  prefs.begin(kPrefsNamespace, true);
  const size_t ssid_length =
      prefs.isKey("ssid") ? prefs.getString("ssid", stored.ssid, sizeof(stored.ssid)) : 0;
  if (prefs.isKey("pass")) {
    prefs.getString("pass", stored.password, sizeof(stored.password));
  }
  prefs.end();
  configured = ssid_length > 0 && stored.ssid[0] != '\0';
  if (!configured) {
    Serial.println("# wifi: not configured (w <ssid> <password>)");
    return;
  }
  connect();
}

bool save(const Credentials& credentials) {
  Preferences prefs;
  if (!prefs.begin(kPrefsNamespace, false)) {
    return false;
  }
  bool ok = prefs.putString("ssid", credentials.ssid) > 0;
  if (credentials.password[0] == '\0') {
    prefs.remove("pass");  // open network
  } else {
    ok = ok && prefs.putString("pass", credentials.password) > 0;
  }
  prefs.end();
  if (!ok) {
    return false;
  }
  stored = credentials;
  configured = true;
  Serial.printf("# wifi: saved \"%s\" (%s)\n", stored.ssid,
                stored.password[0] == '\0' ? "open network" : "password set");
  connect();
  return true;
}

void forget() {
  Preferences prefs;
  prefs.begin(kPrefsNamespace, false);
  prefs.clear();
  prefs.end();
  stored = Credentials{};
  configured = false;
  WiFi.disconnect();
  Serial.println("# wifi: credentials removed");
}

const char* ssid() { return configured ? stored.ssid : ""; }

void print_status() {
  if (!configured) {
    Serial.println("# wifi: not configured (w <ssid> <password>)");
    return;
  }
  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("# wifi: \"%s\" connected, ip %s, rssi %d dBm\n", stored.ssid,
                  WiFi.localIP().toString().c_str(), WiFi.RSSI());
  } else {
    Serial.printf("# wifi: \"%s\" not connected\n", stored.ssid);
  }
}

void poll() {
  if (!configured) {
    link_state = LinkState::kNotConfigured;
    detail_text[0] = '\0';
    return;
  }
  const wl_status_t status = WiFi.status();
  const uint8_t reason = disconnect_reason.load();
  if (status == WL_CONNECTED) {
    if (reported_status != WL_CONNECTED) {
      Serial.printf("# wifi: connected, ip %s, rssi %d dBm\n", WiFi.localIP().toString().c_str(),
                    WiFi.RSSI());
      disconnect_reason.store(0);
      reported_reason = 0;
      // The IP only changes with a new connection.
      std::snprintf(detail_text, sizeof(detail_text), "%s", WiFi.localIP().toString().c_str());
    }
    link_state = LinkState::kConnected;
  } else {
    if (reason != 0 && reason != reported_reason) {
      // Retries keep the same reason; report it once until it changes.
      Serial.printf("# wifi: not connected (%s)\n",
                    WiFi.disconnectReasonName(static_cast<wifi_err_reason_t>(reason)));
      reported_reason = reason;
    }
    std::snprintf(detail_text, sizeof(detail_text), "%s",
                  reason != 0 ? WiFi.disconnectReasonName(static_cast<wifi_err_reason_t>(reason))
                              : stored.ssid);
    link_state = LinkState::kConnecting;
  }
  reported_status = status;
}

LinkState state() { return link_state; }

const char* detail() { return detail_text; }

}  // namespace wifi
