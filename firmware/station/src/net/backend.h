// Connection to the server (device API, docs/guide/devices.md). Runs in its own
// task, so slow or missing servers never stall scale, NFC or display.
//
// The server URL and the device token live in NVS (namespace "backend").
// Without a token the station asks for a pairing code and shows it; after an
// admin entered the code under Administration -> Devices it stores its token
// and sends a heartbeat every minute. A 401 drops the token and pairs again,
// a 403 means the device was disabled. The token is never printed.
//
// Heartbeat replies also bring the server time and, when the station asks for
// one, the command key that signs the server's requests to the local API
// (web/api_routes.cpp); the key is stored in NVS as well and dropped with the token.
#pragma once

#include "api_core.h"
#include "backend_core.h"

namespace backend {

// Loads URL and token and starts the connection task.
void begin();

// Stores a normalized URL and reconnects; false if it could not be stored.
bool set_url(const char* url);
// Removes the URL (the token stays for the next URL of the same server).
void clear_url();
// Forgets the token, command key and page PIN; the station pairs again.
void unpair();

void print_status();

// A tag arrived on the reader: look it up on the server (spool/profile for
// the display; the scan also appears in the server's live scan list).
void submit_scan(const char* uid);

// The server asked for a firmware update (web/api_routes.cpp): the task downloads
// and flashes it next and restarts on success; a failure is reported with the
// next heartbeat. False if the station is not paired or an update is already
// waiting or running.
bool request_update(const api::OtaRequest& request);

// True while an update downloads/flashes (the loop task pauses the NFC
// reader meanwhile) and after it succeeded.
bool updating();
// The new image is ready: the loop task restarts the station (between two
// NFC polls, so the reader is never cut off mid-transfer).
bool restart_due();

// Hardware/software details as a JSON object; sent with a heartbeat
// right away (at most every 5 s, see update_inventory) if it differs from
// what the server last received.
void set_inventory(const char* json);

// What the display shows.
struct Snapshot {
  LinkState state = LinkState::kNoUrl;
  char name[33] = "";              // device name on the server (last heartbeat)
  char detail[24] = "";            // e.g. "HTTP 500", "no answer"
  char code[kCodeBytes + 1] = "";  // while pairing
  // Last tag lookup; the display shows it while `scan_uid` is on the reader.
  ScanState scan_state = ScanState::kNone;
  char scan_uid[21] = "";
  ScanReply scan;
  char scan_failure[24] = "";
};
Snapshot snapshot();

// The stored server URL ("" if none).
void url(char* out, size_t out_size);
// True while the station has a token.
bool paired();

// The command key (api::kKeyBytes); false if the station has none yet.
bool command_key(uint8_t* out);
// Server time from the last heartbeat; not valid() before the first one.
api::Clock server_clock();

}  // namespace backend
