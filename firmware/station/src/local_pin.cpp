#include "local_pin.h"

#include <Arduino.h>
#include <Preferences.h>
#include <mbedtls/md.h>
#include <mbedtls/pkcs5.h>

#include <cstring>

#include "api_core.h"

namespace local_pin {
namespace {

constexpr char kPrefsNamespace[] = "localpin";
constexpr size_t kMaxSaltBytes = 32;
constexpr size_t kHashBytes = 32;
constexpr size_t kMaxPinBytes = 8;

// Written by the server task (pairing) and the loop task (signed request,
// unpair from the page); guarded by `lock`.
SemaphoreHandle_t lock = nullptr;
bool stored = false;
uint8_t salt[kMaxSaltBytes] = {};
size_t salt_length = 0;
uint8_t hash[kHashBytes] = {};
uint32_t iterations = 0;
uint32_t changes = 0;

struct Guard {
  Guard() { xSemaphoreTake(lock, portMAX_DELAY); }
  ~Guard() { xSemaphoreGive(lock); }
};

// Parses into the given fields; false if the hex does not fit.
bool decode(const backend::PinHash& pin, uint8_t* salt_out, size_t& salt_out_length,
            uint8_t* hash_out) {
  salt_out_length = api::from_hex(pin.salt, salt_out, kMaxSaltBytes);
  return salt_out_length > 0 && api::from_hex(pin.hash, hash_out, kHashBytes) == kHashBytes &&
         pin.iterations > 0;
}

}  // namespace

void begin() {
  lock = xSemaphoreCreateMutex();
  Preferences prefs;
  if (!prefs.begin(kPrefsNamespace, true)) {
    return;  // nothing stored yet
  }
  backend::PinHash pin;
  if (prefs.isKey("salt") && prefs.isKey("hash")) {
    prefs.getString("salt", pin.salt, sizeof(pin.salt));
    prefs.getString("hash", pin.hash, sizeof(pin.hash));
    pin.iterations = prefs.getUInt("iter", 0);
  }
  prefs.end();
  Guard guard;
  stored = decode(pin, salt, salt_length, hash);
  iterations = pin.iterations;
}

bool set(const backend::PinHash& pin) {
  uint8_t new_salt[kMaxSaltBytes];
  size_t new_salt_length = 0;
  uint8_t new_hash[kHashBytes];
  if (!decode(pin, new_salt, new_salt_length, new_hash)) {
    return false;
  }
  Preferences prefs;
  if (!prefs.begin(kPrefsNamespace, false)) {
    return false;
  }
  const bool ok = prefs.putString("salt", pin.salt) > 0 && prefs.putString("hash", pin.hash) > 0 &&
                  prefs.putUInt("iter", pin.iterations) > 0;
  prefs.end();
  if (!ok) {
    return false;
  }
  Guard guard;
  std::memcpy(salt, new_salt, new_salt_length);
  salt_length = new_salt_length;
  std::memcpy(hash, new_hash, sizeof(hash));
  iterations = pin.iterations;
  stored = true;
  ++changes;
  Serial.println("# page: PIN set");
  return true;
}

void clear() {
  Preferences prefs;
  if (prefs.begin(kPrefsNamespace, false)) {
    prefs.clear();
    prefs.end();
  }
  Guard guard;
  if (stored) {
    Serial.println("# page: PIN removed");
  }
  stored = false;
  ++changes;
}

bool is_set() {
  Guard guard;
  return stored;
}

uint32_t generation() {
  Guard guard;
  return changes;
}

bool verify(const char* pin) {
  const size_t length = pin != nullptr ? std::strlen(pin) : 0;
  if (length == 0 || length > kMaxPinBytes) {
    return false;
  }
  uint8_t local_salt[kMaxSaltBytes];
  size_t local_salt_length = 0;
  uint8_t expected[kHashBytes];
  uint32_t rounds = 0;
  {
    Guard guard;
    if (!stored) {
      return false;
    }
    std::memcpy(local_salt, salt, salt_length);
    local_salt_length = salt_length;
    std::memcpy(expected, hash, sizeof(expected));
    rounds = iterations;
  }
  uint8_t derived[kHashBytes];
  if (mbedtls_pkcs5_pbkdf2_hmac_ext(MBEDTLS_MD_SHA256, reinterpret_cast<const uint8_t*>(pin),
                                    length, local_salt, local_salt_length, rounds,
                                    sizeof(derived), derived) != 0) {
    return false;
  }
  uint8_t difference = 0;
  for (size_t i = 0; i < kHashBytes; ++i) {
    difference |= static_cast<uint8_t>(derived[i] ^ expected[i]);
  }
  return difference == 0;
}

}  // namespace local_pin
