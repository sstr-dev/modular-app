#include "backend_link.h"

#include <Arduino.h>
#include <HTTPClient.h>
#include <NetworkClientSecure.h>
#include <Preferences.h>
#include <WiFi.h>

#include <cstdio>
#include <cstring>

#include "local_pin.h"
#include "version.h"

namespace backend {
namespace {

constexpr char kPrefsNamespace[] = "backend";
constexpr uint32_t kConnectTimeoutMs = 4000;
constexpr uint32_t kResponseTimeoutMs = 6000;
constexpr uint32_t kTaskStackBytes = 12288;  // TLS handshakes need room
constexpr uint32_t kNoWifiCheckMs = 1000;
constexpr size_t kMaxResponseBytes = 2048;

// Shared between the task and the loop task, guarded by `lock`.
SemaphoreHandle_t lock = nullptr;
TaskHandle_t task = nullptr;
char server_url[kMaxUrlBytes + 1] = "";
char token[kMaxTokenBytes + 1] = "";
bool restart = false;  // config changed: drop the current pairing / delay
char inventory[kMaxInventoryBytes + 1] = "";
bool scan_waiting = false;    // shared.scan_uid still has to be sent
bool inventory_sent = false;  // the server has the current inventory
bool inventory_changed = false;  // send it with a heartbeat right away (once)
Snapshot shared;
// Key for signed requests to the local API (api_core.h) and the server clock.
bool has_key = false;
uint8_t key[api::kKeyBytes] = {};
api::Clock clock;

// Task-local state.
PairingStarted pairing;
bool pairing_open = false;
Backoff backoff;
uint32_t heartbeat_s = 60;
bool heartbeat_due = true;  // send the next heartbeat right away
uint32_t next_heartbeat_ms = 0;

struct Guard {
  Guard() { xSemaphoreTake(lock, portMAX_DELAY); }
  ~Guard() { xSemaphoreGive(lock); }
};

void publish(LinkState state, const char* detail = "", const char* code = "") {
  Guard guard;
  shared.state = state;
  std::snprintf(shared.detail, sizeof(shared.detail), "%s", detail);
  std::snprintf(shared.code, sizeof(shared.code), "%s", code);
}

// Prints a state change once (the task repeats states while retrying).
void report(LinkState state, const char* detail) {
  static LinkState last_state = LinkState::kNoUrl;
  static char last_detail[sizeof(Snapshot::detail)] = "";
  static bool first = true;
  if (!first && state == last_state && std::strcmp(detail, last_detail) == 0) {
    return;
  }
  first = false;
  last_state = state;
  std::snprintf(last_detail, sizeof(last_detail), "%s", detail);
  if (detail[0] != '\0') {
    Serial.printf("# server: %s (%s)\n", state_name(state), detail);
  } else {
    Serial.printf("# server: %s\n", state_name(state));
  }
}

void set_state(LinkState state, const char* detail = "", const char* code = "") {
  publish(state, detail, code);
  report(state, detail);
}

// Takes the tag waiting for a lookup, if any.
bool take_scan(char* uid, size_t uid_size) {
  Guard guard;
  if (!scan_waiting) {
    return false;
  }
  scan_waiting = false;
  std::snprintf(uid, uid_size, "%s", shared.scan_uid);
  return true;
}

void finish_scan(const char* uid, ScanState state, const ScanReply* reply, const char* failure) {
  Guard guard;
  if (std::strcmp(shared.scan_uid, uid) != 0) {
    return;  // another tag arrived meanwhile
  }
  shared.scan_state = state;
  shared.scan = reply != nullptr ? *reply : ScanReply{};
  std::snprintf(shared.scan_failure, sizeof(shared.scan_failure), "%s", failure);
}

// Fails a waiting lookup when the server cannot be asked (no Wi-Fi, ...).
void fail_waiting_scan(const char* why) {
  char uid[sizeof(Snapshot::scan_uid)];
  if (take_scan(uid, sizeof(uid))) {
    finish_scan(uid, ScanState::kFailed, nullptr, why);
  }
}

bool save_setting(const char* name, const char* value) {
  Preferences prefs;
  if (!prefs.begin(kPrefsNamespace, false)) {
    return false;
  }
  bool ok = true;
  if (value[0] == '\0') {
    prefs.remove(name);
  } else {
    ok = prefs.putString(name, value) > 0;
  }
  prefs.end();
  return ok;
}

bool save_token(const char* value) { return save_setting("token", value); }

// Stores a command key (64 hex) or removes it ("").
bool save_key(const char* hex) {
  uint8_t parsed[api::kKeyBytes] = {};
  if (hex[0] != '\0' && !api::parse_key(hex, parsed)) {
    return false;
  }
  if (!save_setting("cmdkey", hex)) {
    return false;
  }
  Guard guard;
  std::memcpy(key, parsed, sizeof(key));
  has_key = hex[0] != '\0';
  return true;
}

struct Response {
  int status = 0;  // HTTP status, or < 0 for a connection error
  char body[kMaxResponseBytes + 1] = "";
  size_t length = 0;
};

// POST `body` to <url>/api/v1<path>. Blocks this task only.
void post(const char* base, const char* path, const char* body, const char* auth, Response& out) {
  // https: certificate checked against the CA bundle built into ESP-IDF
  // (public CAs such as Let's Encrypt; self-signed certificates fail).
  WiFiClient plain;
  NetworkClientSecure secure;
  const bool tls = is_https(base);
  if (tls) {
    secure.useBuiltinCACertBundle();
  }
  NetworkClient& client = tls ? static_cast<NetworkClient&>(secure) : plain;
  HTTPClient http;
  http.setConnectTimeout(kConnectTimeoutMs);
  http.setTimeout(kResponseTimeoutMs);
  char full[kMaxUrlBytes + 96];
  std::snprintf(full, sizeof(full), "%s%s%s", base, kApiPrefix, path);
  out = Response{};
  if (!http.begin(client, full)) {
    out.status = -1;
    return;
  }
  http.addHeader("Content-Type", "application/json");
  if (auth != nullptr && auth[0] != '\0') {
    char header[kMaxTokenBytes + 8];
    std::snprintf(header, sizeof(header), "Device %s", auth);
    http.addHeader("Authorization", header);
  }
  out.status = http.POST(String(body));
  if (out.status > 0) {
    const String text = http.getString();
    out.length = text.length() < kMaxResponseBytes ? text.length() : kMaxResponseBytes;
    std::memcpy(out.body, text.c_str(), out.length);
    out.body[out.length] = '\0';
  }
  http.end();
}

void describe_failure(const Response& response, char* out, size_t out_size) {
  if (response.status > 0) {
    std::snprintf(out, out_size, "HTTP %d", response.status);
  } else {
    std::snprintf(out, out_size, "no answer");
  }
}

// Drops a rejected token (and the command key of that pairing); the next
// step pairs again.
void drop_token() {
  Serial.println("# server: token rejected - pairing again");
  save_token("");
  save_key("");
  local_pin::clear();
  Guard guard;
  token[0] = '\0';
}

// Returns how long to wait before the next heartbeat (0: right away).
uint32_t send_heartbeat(const char* base, const char* current_token) {
  static Response response;  // task-only; keeps 2 KB off the stack
  char failure[sizeof(Snapshot::detail)];
  char sent_inventory[kMaxInventoryBytes + 1] = "";
  bool key_known = false;
  {
    Guard guard;
    if (!inventory_sent) {
      std::memcpy(sent_inventory, inventory, sizeof(sent_inventory));
    }
    key_known = has_key;
  }
  static char beat[kMaxInventoryBytes + 256];
  if (!build_heartbeat(STATION_FIRMWARE_VERSION, WiFi.RSSI(), millis() / 1000, ESP.getFreeHeap(),
                       key_known, sent_inventory, beat, sizeof(beat))) {
    // Inventory unusable: send the heartbeat without it.
    build_heartbeat(STATION_FIRMWARE_VERSION, WiFi.RSSI(), millis() / 1000, ESP.getFreeHeap(),
                    key_known, nullptr, beat, sizeof(beat));
    sent_inventory[0] = '\0';
  }
  post(base, "/devices/heartbeat", beat, current_token, response);
  if (response.status == 401) {
    drop_token();
    return 0;
  }
  if (response.status == 403) {
    set_state(LinkState::kDisabled);
    return heartbeat_s * 1000;
  }
  HeartbeatReply reply;
  if (response.status != 200 || !parse_heartbeat(response.body, response.length, reply)) {
    describe_failure(response, failure, sizeof(failure));
    set_state(LinkState::kOffline, response.status == 200 ? "bad answer" : failure);
    return backoff.next_s() * 1000;
  }
  backoff.reset();
  heartbeat_s = reply.heartbeat_seconds;
  if (reply.server_epoch != 0) {
    Guard guard;
    clock.set(reply.server_epoch, millis());
  }
  if (reply.has_command_key) {
    Serial.println(save_key(reply.command_key) ? "# server: command key stored"
                                               : "# server: storing the command key failed");
  }
  if (sent_inventory[0] != '\0') {
    Guard guard;
    // Only if it did not change meanwhile.
    inventory_sent = std::strcmp(inventory, sent_inventory) == 0;
  }
  if (reply.has_token) {
    // Rotated by an admin; the old token stays valid until we use this one.
    if (save_token(reply.token)) {
      Guard guard;
      std::memcpy(token, reply.token, sizeof(token));
      Serial.println("# server: new token stored");
    }
  }
  {
    Guard guard;
    std::snprintf(shared.name, sizeof(shared.name), "%s", reply.name);
  }
  set_state(LinkState::kOnline);
  return heartbeat_s * 1000;
}

// Looks up a tag; the result goes to the display snapshot.
void send_scan(const char* base, const char* current_token, const char* uid) {
  char body[64];
  build_scan_request(uid, body, sizeof(body));
  static Response response;  // task-only; keeps 2 KB off the stack
  post(base, "/nfc/device-scans", body, current_token, response);
  if (response.status == 401) {
    drop_token();
    heartbeat_due = true;
    finish_scan(uid, ScanState::kFailed, nullptr, "not paired");
    return;
  }
  if (response.status == 403) {
    set_state(LinkState::kDisabled);
    finish_scan(uid, ScanState::kFailed, nullptr, "device disabled");
    return;
  }
  ScanReply reply;
  if (response.status != 200 || !parse_scan_reply(response.body, response.length, reply)) {
    char failure[sizeof(Snapshot::scan_failure)];
    if (response.status == 200) {
      std::snprintf(failure, sizeof(failure), "bad answer");
    } else {
      describe_failure(response, failure, sizeof(failure));
    }
    Serial.printf("# server: tag lookup failed (%s)\n", failure);
    finish_scan(uid, ScanState::kFailed, nullptr, failure);
    return;
  }
  char detail[48];
  format_scan_detail(reply, detail, sizeof(detail));
  switch (reply.kind) {
    case ScanKind::kSpool:
    case ScanKind::kProfile:
      Serial.printf("# server: tag %s = %s%s%s\n", uid, reply.title, detail[0] ? " - " : "",
                    detail);
      break;
    case ScanKind::kUnknown:
      Serial.printf("# server: tag %s is not assigned\n", uid);
      break;
    case ScanKind::kError:
      Serial.printf("# server: tag %s lookup error (%s)\n", uid, reply.error);
      break;
  }
  finish_scan(uid, ScanState::kDone, &reply, "");
}

// One step of the state machine; returns how long to wait before the next one.
uint32_t step() {
  char base[kMaxUrlBytes + 1];
  char current_token[kMaxTokenBytes + 1];
  {
    Guard guard;
    std::memcpy(base, server_url, sizeof(base));
    std::memcpy(current_token, token, sizeof(current_token));
    if (restart) {
      restart = false;
      pairing_open = false;
      heartbeat_due = true;
      backoff.reset();
    }
  }
  if (base[0] == '\0') {
    pairing_open = false;
    fail_waiting_scan("no server set up");
    set_state(LinkState::kNoUrl);
    return portMAX_DELAY;  // woken by set_url()
  }
  if (WiFi.status() != WL_CONNECTED) {
    fail_waiting_scan("no Wi-Fi");
    set_state(LinkState::kNoWifi);
    return kNoWifiCheckMs;
  }

  static Response response;  // task-only; keeps 2 KB off the stack
  char body[192];
  char failure[sizeof(Snapshot::detail)];

  if (current_token[0] == '\0') {
    fail_waiting_scan("not paired");
    if (!pairing_open) {
      build_pairing_request(STATION_FIRMWARE_VERSION, body, sizeof(body));
      post(base, "/devices/pairing", body, nullptr, response);
      if (response.status != 201 ||
          !parse_pairing_started(response.body, response.length, pairing)) {
        describe_failure(response, failure, sizeof(failure));
        set_state(LinkState::kOffline, failure);
        return backoff.next_s() * 1000;
      }
      pairing_open = true;
      backoff.reset();
      Serial.printf("# server: pairing code %s - enter it under Administration > Devices\n",
                    pairing.code);
      set_state(LinkState::kPairing, "", pairing.code);
      return pairing.poll_seconds * 1000;
    }
    build_poll_request(pairing.secret, body, sizeof(body));
    char path[64];
    std::snprintf(path, sizeof(path), "/devices/pairing/%s/poll", pairing.pairing_id);
    post(base, path, body, nullptr, response);
    if (response.status == 404) {  // expired: ask for a new code
      pairing_open = false;
      return 0;
    }
    if (response.status != 200) {
      describe_failure(response, failure, sizeof(failure));
      set_state(LinkState::kOffline, failure);  // keep the code, retry
      return backoff.next_s() * 1000;
    }
    char new_token[kMaxTokenBytes + 1];
    PinHash pin;
    bool has_pin = false;
    switch (parse_poll(response.body, response.length, new_token, sizeof(new_token), &pin,
                       &has_pin)) {
      case PollResult::kPending:
        backoff.reset();
        set_state(LinkState::kPairing, "", pairing.code);
        return pairing.poll_seconds * 1000;
      case PollResult::kApproved: {
        pairing_open = false;
        if (!save_token(new_token)) {
          set_state(LinkState::kOffline, "flash write failed");
          return backoff.next_s() * 1000;
        }
        if (!has_pin || !local_pin::set(pin)) {
          local_pin::clear();  // no PIN from this pairing: settings page stays locked
        }
        Guard guard;
        std::memcpy(token, new_token, sizeof(token));
        inventory_sent = false;  // new device record on the server
        heartbeat_due = true;
        Serial.println("# server: paired, token stored");
        return 0;  // heartbeat right away
      }
      case PollResult::kInvalid:
        break;
    }
    set_state(LinkState::kOffline, "bad answer");
    return backoff.next_s() * 1000;
  }

  char uid[sizeof(Snapshot::scan_uid)];
  if (take_scan(uid, sizeof(uid))) {
    send_scan(base, current_token, uid);
    return 0;  // then check whether a heartbeat is due
  }
  {
    Guard guard;
    if (inventory_changed) {  // e.g. the IP after connecting: tell the server now
      inventory_changed = false;
      heartbeat_due = true;
    }
  }
  const uint32_t now = millis();
  if (!heartbeat_due && static_cast<int32_t>(next_heartbeat_ms - now) > 0) {
    return next_heartbeat_ms - now;
  }
  const uint32_t wait_ms = send_heartbeat(base, current_token);
  heartbeat_due = wait_ms == 0;
  next_heartbeat_ms = millis() + wait_ms;
  return wait_ms;
}

void run(void*) {
  for (;;) {
    const uint32_t wait_ms = step();
    if (wait_ms == 0) {
      continue;
    }
    // Sleeps until the delay ends or a config change notifies the task.
    ulTaskNotifyTake(pdTRUE, wait_ms == portMAX_DELAY ? portMAX_DELAY : pdMS_TO_TICKS(wait_ms));
  }
}

void wake() {
  {
    Guard guard;
    restart = true;
  }
  if (task != nullptr) {
    xTaskNotifyGive(task);
  }
}

}  // namespace

void begin() {
  lock = xSemaphoreCreateMutex();
  Preferences prefs;
  prefs.begin(kPrefsNamespace, true);
  if (prefs.isKey("url")) {
    prefs.getString("url", server_url, sizeof(server_url));
  }
  if (prefs.isKey("token")) {
    prefs.getString("token", token, sizeof(token));
  }
  if (prefs.isKey("cmdkey")) {
    char hex[api::kKeyHexBytes + 1] = "";
    prefs.getString("cmdkey", hex, sizeof(hex));
    has_key = api::parse_key(hex, key);
  }
  prefs.end();
  if (server_url[0] == '\0') {
    Serial.println("# server: not set up (u <url>)");
  } else {
    Serial.printf("# server: %s, %s\n", server_url, token[0] != '\0' ? "paired" : "not paired");
  }
  xTaskCreatePinnedToCore(run, "backend", kTaskStackBytes, nullptr, 1, &task, 0);
}

bool set_url(const char* value) {
  Preferences prefs;
  if (!prefs.begin(kPrefsNamespace, false)) {
    return false;
  }
  const bool ok = prefs.putString("url", value) > 0;
  prefs.end();
  if (!ok) {
    return false;
  }
  {
    Guard guard;
    std::snprintf(server_url, sizeof(server_url), "%s", value);
  }
  Serial.printf("# server: url %s\n", value);
  wake();
  return true;
}

void clear_url() {
  Preferences prefs;
  prefs.begin(kPrefsNamespace, false);
  prefs.remove("url");
  prefs.end();
  {
    Guard guard;
    server_url[0] = '\0';
  }
  Serial.println("# server: url removed");
  wake();
}

void unpair() {
  save_token("");
  save_key("");
  local_pin::clear();
  {
    Guard guard;
    token[0] = '\0';
  }
  Serial.println("# server: token removed, pairing again");
  wake();
}

void print_status() {
  Snapshot now = snapshot();
  bool paired = false;
  char current_url[kMaxUrlBytes + 1];
  {
    Guard guard;
    paired = token[0] != '\0';
    std::memcpy(current_url, server_url, sizeof(current_url));
  }
  Serial.printf("# server: %s, %s, %s%s%s%s\n", current_url[0] != '\0' ? current_url : "no url",
                paired ? "paired" : "not paired", state_name(now.state),
                now.detail[0] != '\0' ? " (" : "", now.detail, now.detail[0] != '\0' ? ")" : "");
  if (now.state == LinkState::kPairing) {
    Serial.printf("# server: pairing code %s\n", now.code);
  }
}

void submit_scan(const char* uid) {
  {
    Guard guard;
    std::snprintf(shared.scan_uid, sizeof(shared.scan_uid), "%s", uid);
    shared.scan_state = ScanState::kPending;
    shared.scan = ScanReply{};
    shared.scan_failure[0] = '\0';
    scan_waiting = true;
  }
  if (task != nullptr) {
    xTaskNotifyGive(task);  // no restart: only look up the tag
  }
}

void set_inventory(const char* json) {
  {
    Guard guard;
    if (std::strcmp(json, inventory) == 0) {
      return;
    }
    std::snprintf(inventory, sizeof(inventory), "%s", json);
    inventory_sent = false;
    inventory_changed = true;
  }
  if (task != nullptr) {
    xTaskNotifyGive(task);  // no restart: only send the heartbeat earlier
  }
}

Snapshot snapshot() {
  Guard guard;
  return shared;
}

void url(char* out, size_t out_size) {
  Guard guard;
  std::snprintf(out, out_size, "%s", server_url);
}

bool paired() {
  Guard guard;
  return token[0] != '\0';
}

bool command_key(uint8_t* out) {
  Guard guard;
  if (has_key) {
    std::memcpy(out, key, sizeof(key));
  }
  return has_key;
}

api::Clock server_clock() {
  Guard guard;
  return clock;
}

}  // namespace backend
