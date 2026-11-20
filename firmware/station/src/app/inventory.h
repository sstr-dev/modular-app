// Hardware and software details for the server's device page (heartbeat
// field `inventory`): firmware, chip, memory, reader, display, scale, the
// LAN address of the local API and the actions it serves. Sent only when
// something changes.
#pragma once

#include <esp_system.h>

namespace inventory {

// Rebuilds the inventory (at most every 5 s) and hands it to the backend
// task, which sends it if it changed. Call from loop().
void update();

// "power on", "crash", "watchdog", ...
const char* reset_reason_text(esp_reset_reason_t reason);

}  // namespace inventory
