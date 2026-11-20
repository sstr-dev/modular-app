#include "store/settings.h"

#include <Preferences.h>

namespace store {
namespace {

constexpr char kScale[] = "scale";
constexpr char kWifi[] = "wifi";
constexpr char kBackend[] = "backend";
constexpr char kPin[] = "localpin";

const char* backend_key(BackendValue value) {
  switch (value) {
    case BackendValue::kUrl:
      return "url";
    case BackendValue::kToken:
      return "token";
    case BackendValue::kCommandKey:
      return "cmdkey";
  }
  return "";
}

// getString() on a missing key logs an error; check first.
size_t read_string(Preferences& prefs, const char* key, char* out, size_t out_size) {
  out[0] = '\0';
  return prefs.isKey(key) ? prefs.getString(key, out, out_size) : 0;
}

void clear_namespace(const char* name) {
  Preferences prefs;
  if (prefs.begin(name, false)) {
    prefs.clear();
    prefs.end();
  }
}

}  // namespace

ScaleSettings load_scale(uint16_t default_display_s) {
  ScaleSettings settings;
  Preferences prefs;
  prefs.begin(kScale, true);
  settings.calibration.offset = prefs.getInt("offset", 0);
  settings.calibration.factor = prefs.getFloat("factor", 1.0f);
  settings.auto_tare = prefs.getBool("auto_tare", true);
  settings.display_timeout_s = prefs.getUShort("display_s", default_display_s);
  prefs.end();
  return settings;
}

bool save_calibration(const scale::Calibration& calibration, bool auto_tare) {
  Preferences prefs;
  if (!prefs.begin(kScale, false)) {
    return false;
  }
  const bool ok = prefs.putInt("offset", calibration.offset) > 0 &&
                  prefs.putFloat("factor", calibration.factor) > 0 &&
                  prefs.putBool("auto_tare", auto_tare) > 0;
  prefs.end();
  return ok;
}

bool save_display_timeout(uint16_t seconds) {
  Preferences prefs;
  if (!prefs.begin(kScale, false)) {
    return false;
  }
  const bool ok = prefs.putUShort("display_s", seconds) > 0;
  prefs.end();
  return ok;
}

bool load_wifi(wifi::Credentials& out) {
  out = wifi::Credentials{};
  Preferences prefs;
  if (!prefs.begin(kWifi, true)) {
    return false;
  }
  const size_t ssid_length = read_string(prefs, "ssid", out.ssid, sizeof(out.ssid));
  read_string(prefs, "pass", out.password, sizeof(out.password));
  prefs.end();
  return ssid_length > 0 && out.ssid[0] != '\0';
}

bool save_wifi(const wifi::Credentials& credentials) {
  Preferences prefs;
  if (!prefs.begin(kWifi, false)) {
    return false;
  }
  bool ok = prefs.putString("ssid", credentials.ssid) > 0;
  if (credentials.password[0] == '\0') {
    prefs.remove("pass");  // open network
  } else {
    ok = ok && prefs.putString("pass", credentials.password) > 0;
  }
  prefs.end();
  return ok;
}

void clear_wifi() { clear_namespace(kWifi); }

void load_backend(BackendValue value, char* out, size_t out_size) {
  out[0] = '\0';
  Preferences prefs;
  if (prefs.begin(kBackend, true)) {
    read_string(prefs, backend_key(value), out, out_size);
    prefs.end();
  }
}

bool save_backend(BackendValue value, const char* text) {
  Preferences prefs;
  if (!prefs.begin(kBackend, false)) {
    return false;
  }
  bool ok = true;
  if (text[0] == '\0') {
    prefs.remove(backend_key(value));
  } else {
    ok = prefs.putString(backend_key(value), text) > 0;
  }
  prefs.end();
  return ok;
}

bool load_pin(backend::PinHash& out) {
  out = backend::PinHash{};
  Preferences prefs;
  if (!prefs.begin(kPin, true)) {
    return false;  // nothing stored yet
  }
  const bool found = prefs.isKey("salt") && prefs.isKey("hash");
  if (found) {
    prefs.getString("salt", out.salt, sizeof(out.salt));
    prefs.getString("hash", out.hash, sizeof(out.hash));
    out.iterations = prefs.getUInt("iter", 0);
  }
  prefs.end();
  return found;
}

bool save_pin(const backend::PinHash& pin) {
  Preferences prefs;
  if (!prefs.begin(kPin, false)) {
    return false;
  }
  const bool ok = prefs.putString("salt", pin.salt) > 0 && prefs.putString("hash", pin.hash) > 0 &&
                  prefs.putUInt("iter", pin.iterations) > 0;
  prefs.end();
  return ok;
}

void clear_pin() { clear_namespace(kPin); }

}  // namespace store
