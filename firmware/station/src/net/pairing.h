// Pairing with the server for a station without token (docs/guide/devices.md
// "Pairing"): ask for a 6-digit code, show it, poll until an admin entered
// it under Administration > Devices, then take the token (and the PIN hash
// for the local page). Runs in the backend task (net/backend.cpp), which
// stores what pairing returns.
#pragma once

#include <cstddef>
#include <cstdint>

#include "backend_core.h"

namespace pairing {

struct Step {
  bool approved = false;
  uint32_t wait_ms = 0;  // before the next step (not approved)
  // For the display and the log (not approved).
  backend::LinkState state = backend::LinkState::kPairing;
  char detail[24] = "";
  char code[backend::kCodeBytes + 1] = "";
  // Approved: the long-lived token and, if the server sent one, the PIN.
  char token[backend::kMaxTokenBytes + 1] = "";
  bool has_pin = false;
  backend::PinHash pin;
};

// One step: request a code, or ask whether it was entered. Blocks the
// calling task for one HTTP request.
void step(const char* base_url, Step& out);

// Forgets an open code (e.g. the server URL changed); the next step asks
// for a new one.
void reset();

}  // namespace pairing
