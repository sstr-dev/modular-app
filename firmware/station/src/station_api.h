// Local HTTP server of the station (port 80, docs/devices.md "Local page and
// API"). Runs in the loop task, so requests that use the NFC reader never race
// with tag polling.
//
// For people in the LAN (page_core.h):
//   GET  /             status, no login
//   GET  /settings     PIN login; then Wi-Fi, server URL, unpair, restart
//   POST /login, /logout, /settings/wifi, /settings/server,
//        /settings/unpair, /settings/restart
//
// For the server, signed with the command key (api_core.h); unsigned, forged,
// old or repeated requests are rejected:
//   POST /api/v1/nfc/read  tag on the reader: UID, type, NTAG memory (hex)
//   POST /api/v1/pin       new PIN hash for the settings page
#pragma once

#include <cstddef>

#include "page_core.h"

namespace station_api {

// Fills up to `max` status rows (strings must stay valid until the next
// call); returns how many.
using StatusRows = size_t (*)(page::Row* rows, size_t max);

void begin(StatusRows status_rows);

// Starts listening once Wi-Fi is connected and answers waiting requests;
// call from loop(). A request that reads a tag blocks for up to ~2 s, a PIN
// check ~0.1 s.
void poll();

}  // namespace station_api
