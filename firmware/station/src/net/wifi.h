// Wi-Fi connection of the station. The credentials live in NVS
// (store/settings.h, namespace "wifi"), set with the serial command `w`;
// they survive `pio run -t upload` and are lost on a full flash erase. The
// password is never printed.
#pragma once

#include "wifi_core.h"

namespace wifi {

// Loads the stored credentials and starts connecting if there are any.
void begin();

// Stores the credentials and (re)connects with them.
bool save(const Credentials& credentials);

// Removes the stored credentials and disconnects.
void forget();

// Prints the stored SSID and the connection state (never the password).
void print_status();

// Prints connection changes ("# wifi: connected ...", reasons for failures)
// and updates state() and detail().
void poll();

// The stored SSID ("" when not configured).
const char* ssid();

// Connection state as of the last poll().
LinkState state();

// For the display: the IP when connected; while connecting the last failure
// reason (e.g. "NO_AP_FOUND") or, before the first failure, the SSID; "" when
// not configured. Valid until the next poll().
const char* detail();

}  // namespace wifi
