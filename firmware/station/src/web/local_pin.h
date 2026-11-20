// PIN of the local settings page. The server sets it at pairing or with "Set
// PIN" (signed request); the station keeps only the PBKDF2-HMAC-SHA256 hash
// in NVS (store/settings.h, namespace "localpin"). Unpairing removes it.
#pragma once

#include <cstdint>

#include "backend_core.h"

namespace local_pin {

// Loads the stored hash.
void begin();

bool set(const backend::PinHash& pin);
void clear();
bool is_set();

// Checks a PIN (~0.1 s for 10000 iterations).
bool verify(const char* pin);

// Changes with every set()/clear(); sessions of an older PIN end.
uint32_t generation();

}  // namespace local_pin
