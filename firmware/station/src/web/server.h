// Local HTTP server of the station (port 80, docs/guide/devices.md "Local page" and
// "Server requests to the device"). Runs in the loop task, so requests that
// use the NFC reader never race with tag polling.
//
// Two kinds of routes share it:
//   page routes (page_routes.cpp)  for people in the LAN: status without
//       login, settings behind the PIN (session cookie)
//   API routes (api_routes.cpp)    for the server: signed with the command
//       key; unsigned, forged, old or repeated requests are rejected and
//       every answer is signed
#pragma once

#include <cstddef>

#include "page_core.h"

namespace web {

// Rows of the status page (strings valid until the next call); returns how many.
using StatusRows = size_t (*)(page::Row* rows, size_t max);

void begin(StatusRows status_rows);

// Starts listening once Wi-Fi is connected and answers waiting requests;
// call from loop(). A request that reads a tag blocks for up to ~2 s, a PIN
// check ~0.1 s.
void poll();

}  // namespace web
