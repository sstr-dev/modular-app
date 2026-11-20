#include "net/backend.h"

#include <Arduino.h>
#include <WiFi.h>

#include <cstdio>
#include <cstring>

#include "net/http_client.h"
#include "net/ota.h"
#include "net/pairing.h"
#include "store/settings.h"
#include "version.h"
#include "web/local_pin.h"

namespace backend {
namespace {

constexpr uint32_t kTaskStackBytes = 12288;  // TLS handshakes need room
constexpr uint32_t kNoWifiCheckMs = 1000;

// Work for the task, highest priority first. Each kind is pending at most
// once; its data lives next to it (scan: shared.scan_uid, update:
// update_request).
enum class Job : uint8_t { kUpdate, kScan, kHeartbeat, kCount };

// Shared between the task and the loop task, guarded by `lock`.
SemaphoreHandle_t lock = nullptr;
TaskHandle_t task = nullptr;
char server_url[kMaxUrlBytes + 1] = "";
char token[kMaxTokenBytes + 1] = "";
bool restart = false;      // config changed: drop the current pairing / delay
uint8_t pending_jobs = 0;  // bit per Job
char inventory[kMaxInventoryBytes + 1] = "";
bool inventory_sent = false;  // the server has the current inventory
Snapshot shared;
// Key for signed requests to the local API (api_core.h) and the server clock.
bool has_key = false;
uint8_t key[api::kKeyBytes] = {};
api::Clock clock;
bool update_running = false;  // downloading/flashing; also true after success until the restart
bool restart_after_update = false;  // new image ready: the loop task restarts
api::OtaRequest update_request;

// Task-local state.
Backoff backoff;
uint32_t heartbeat_s = 60;
uint32_t next_heartbeat_ms = 0;
char update_error[64] = "";  // why the last update failed; sent with the next heartbeat

struct Guard {
  Guard() { xSemaphoreTake(lock, portMAX_DELAY); }
  ~Guard() { xSemaphoreGive(lock); }
};

constexpr uint8_t job_bit(Job job) { return static_cast<uint8_t>(1u << static_cast<uint8_t>(job)); }

// Caller holds the lock.
void add_job(Job job) { pending_jobs |= job_bit(job); }

// Queues a job and wakes the task (without dropping a pairing).
void post(Job job) {
  {
    Guard guard;
    add_job(job);
  }
  if (task != nullptr) {
    xTaskNotifyGive(task);
  }
}

// Takes the most urgent pending job.
bool take_job(Job& out) {
  Guard guard;
  for (uint8_t i = 0; i < static_cast<uint8_t>(Job::kCount); ++i) {
    const Job job = static_cast<Job>(i);
    if ((pending_jobs & job_bit(job)) != 0) {
      pending_jobs &= static_cast<uint8_t>(~job_bit(job));
      out = job;
      return true;
    }
  }
  return false;
}

// Removes a pending job; true if it was pending.
bool cancel_job(Job job) {
  Guard guard;
  const bool was = (pending_jobs & job_bit(job)) != 0;
  pending_jobs &= static_cast<uint8_t>(~job_bit(job));
  return was;
}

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

void finish_scan(const char* uid, ScanState state, const ScanReply* reply, const char* failure) {
  Guard guard;
  if (std::strcmp(shared.scan_uid, uid) != 0) {
    return;  // another tag arrived meanwhile
  }
  shared.scan_state = state;
  shared.scan = reply != nullptr ? *reply : ScanReply{};
  std::snprintf(shared.scan_failure, sizeof(shared.scan_failure), "%s", failure);
}

void current_scan_uid(char* out, size_t out_size) {
  Guard guard;
  std::snprintf(out, out_size, "%s", shared.scan_uid);
}

// Fails a waiting lookup when the server cannot be asked (no Wi-Fi, ...).
void fail_waiting_scan(const char* why) {
  if (!cancel_job(Job::kScan)) {
    return;
  }
  char uid[sizeof(Snapshot::scan_uid)];
  current_scan_uid(uid, sizeof(uid));
  finish_scan(uid, ScanState::kFailed, nullptr, why);
}

bool save_token(const char* value) {
  return store::save_backend(store::BackendValue::kToken, value);
}

// Stores a command key (64 hex) or removes it ("").
bool save_key(const char* hex) {
  uint8_t parsed[api::kKeyBytes] = {};
  if (hex[0] != '\0' && !api::parse_key(hex, parsed)) {
    return false;
  }
  if (!store::save_backend(store::BackendValue::kCommandKey, hex)) {
    return false;
  }
  Guard guard;
  std::memcpy(key, parsed, sizeof(key));
  has_key = hex[0] != '\0';
  return true;
}

// Forgets token, command key and PIN (and a waiting update); pairs again.
void forget_pairing() {
  save_token("");
  save_key("");
  local_pin::clear();
  cancel_job(Job::kUpdate);
  Guard guard;
  token[0] = '\0';
}

// Returns how long to wait before the next heartbeat (0: right away).
uint32_t send_heartbeat(const char* base, const char* current_token) {
  static http::Response response;  // task-only; keeps 2 KB off the stack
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
                       key_known, sent_inventory, beat, sizeof(beat), update_error)) {
    // Inventory unusable: send the heartbeat without it.
    build_heartbeat(STATION_FIRMWARE_VERSION, WiFi.RSSI(), millis() / 1000, ESP.getFreeHeap(),
                    key_known, nullptr, beat, sizeof(beat), update_error);
    sent_inventory[0] = '\0';
  }
  http::post_api(base, "/devices/heartbeat", beat, current_token, response);
  if (response.status == 401) {
    Serial.println("# server: token rejected - pairing again");
    forget_pairing();
    return 0;
  }
  if (response.status == 403) {
    set_state(LinkState::kDisabled);
    return heartbeat_s * 1000;
  }
  HeartbeatReply reply;
  if (response.status != 200 || !parse_heartbeat(response.body, response.length, reply)) {
    http::describe_failure(response, failure, sizeof(failure));
    set_state(LinkState::kOffline, response.status == 200 ? "bad answer" : failure);
    return backoff.next_s() * 1000;
  }
  backoff.reset();
  update_error[0] = '\0';  // the server has it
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

// Looks up the tag on the reader; the result goes to the display snapshot.
void send_scan(const char* base, const char* current_token) {
  char uid[sizeof(Snapshot::scan_uid)];
  current_scan_uid(uid, sizeof(uid));
  char body[64];
  build_scan_request(uid, body, sizeof(body));
  static http::Response response;  // task-only; keeps 2 KB off the stack
  http::post_api(base, "/nfc/device-scans", body, current_token, response);
  if (response.status == 401) {
    Serial.println("# server: token rejected - pairing again");
    forget_pairing();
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
      http::describe_failure(response, failure, sizeof(failure));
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

void show_progress(uint8_t percent) {
  char detail[8];
  std::snprintf(detail, sizeof(detail), "%u%%", static_cast<unsigned>(percent));
  publish(LinkState::kUpdating, detail);
  if (percent % 25 == 0) {
    Serial.printf("# ota: %s\n", detail);
  }
}

// Downloads and flashes the requested image; restarts on success.
void run_update(const char* base, const char* current_token) {
  api::OtaRequest request;
  {
    Guard guard;
    request = update_request;
    update_running = true;
  }
  set_state(LinkState::kUpdating, "0%");
  if (ota::install(base, current_token, request, show_progress, update_error,
                   sizeof(update_error))) {
    // Not ESP.restart() here: the loop task may be in the middle of an I2C
    // transfer with the NFC reader, which then keeps the bus blocked until it
    // is power-cycled. The loop task restarts between two polls instead.
    set_state(LinkState::kUpdating, "restarting");
    Guard guard;
    restart_after_update = true;
    return;
  }
  Guard guard;
  update_running = false;
}

// Without a token: one pairing step (net/pairing.h); stores the token once
// an admin entered the code. Returns how long to wait before the next step.
uint32_t pair(const char* base) {
  static pairing::Step result;  // task-only; holds token and PIN hash
  pairing::step(base, result);
  if (!result.approved) {
    set_state(result.state, result.detail, result.code);
    return result.wait_ms;
  }
  if (!save_token(result.token)) {
    set_state(LinkState::kOffline, "flash write failed");
    return backoff.next_s() * 1000;
  }
  if (!result.has_pin || !local_pin::set(result.pin)) {
    local_pin::clear();  // no PIN from this pairing: settings page stays locked
  }
  Guard guard;
  std::memcpy(token, result.token, sizeof(token));
  inventory_sent = false;  // new device record on the server
  add_job(Job::kHeartbeat);
  Serial.println("# server: paired, token stored");
  return 0;
}

// One step of the task; returns how long to wait before the next one.
uint32_t step() {
  char base[kMaxUrlBytes + 1];
  char current_token[kMaxTokenBytes + 1];
  bool config_changed = false;
  {
    Guard guard;
    std::memcpy(base, server_url, sizeof(base));
    std::memcpy(current_token, token, sizeof(current_token));
    config_changed = restart;
    if (restart) {
      restart = false;
      add_job(Job::kHeartbeat);
    }
  }
  {
    Guard guard;
    if (restart_after_update) {
      return portMAX_DELAY;  // nothing more to do until the restart
    }
  }
  if (config_changed) {
    pairing::reset();  // a code from the old server is no use
    backoff.reset();
  }
  if (base[0] == '\0') {
    pairing::reset();
    fail_waiting_scan("no server set up");
    set_state(LinkState::kNoUrl);
    return portMAX_DELAY;  // woken by set_url()
  }
  if (WiFi.status() != WL_CONNECTED) {
    fail_waiting_scan("no Wi-Fi");
    set_state(LinkState::kNoWifi);
    return kNoWifiCheckMs;
  }
  if (current_token[0] == '\0') {
    fail_waiting_scan("not paired");
    return pair(base);
  }

  if (static_cast<int32_t>(millis() - next_heartbeat_ms) >= 0) {
    Guard guard;
    add_job(Job::kHeartbeat);
  }
  Job job;
  if (!take_job(job)) {
    const int32_t remaining = static_cast<int32_t>(next_heartbeat_ms - millis());
    return remaining > 0 ? static_cast<uint32_t>(remaining) : 0;
  }
  switch (job) {
    case Job::kUpdate:
      run_update(base, current_token);
      post(Job::kHeartbeat);  // report the outcome (or the old version) right away
      break;
    case Job::kScan:
      send_scan(base, current_token);
      break;
    case Job::kHeartbeat:
      next_heartbeat_ms = millis() + send_heartbeat(base, current_token);
      break;
    case Job::kCount:
      break;
  }
  return 0;  // look at the next job
}

void run(void*) {
  for (;;) {
    const uint32_t wait_ms = step();
    if (wait_ms == 0) {
      continue;
    }
    // Sleeps until the delay ends or a job or config change notifies the task.
    ulTaskNotifyTake(pdTRUE, wait_ms == portMAX_DELAY ? portMAX_DELAY : pdMS_TO_TICKS(wait_ms));
  }
}

// Config changed: drop a pairing in progress, reset retry delays.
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
  store::load_backend(store::BackendValue::kUrl, server_url, sizeof(server_url));
  store::load_backend(store::BackendValue::kToken, token, sizeof(token));
  char hex[api::kKeyHexBytes + 1];
  store::load_backend(store::BackendValue::kCommandKey, hex, sizeof(hex));
  has_key = hex[0] != '\0' && api::parse_key(hex, key);
  if (server_url[0] == '\0') {
    Serial.println("# server: not set up (u <url>)");
  } else {
    Serial.printf("# server: %s, %s\n", server_url, token[0] != '\0' ? "paired" : "not paired");
  }
  pending_jobs = job_bit(Job::kHeartbeat);  // first heartbeat right away
  xTaskCreatePinnedToCore(run, "backend", kTaskStackBytes, nullptr, 1, &task, 0);
}

bool set_url(const char* value) {
  if (!store::save_backend(store::BackendValue::kUrl, value)) {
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
  store::save_backend(store::BackendValue::kUrl, "");
  {
    Guard guard;
    server_url[0] = '\0';
  }
  Serial.println("# server: url removed");
  wake();
}

void unpair() {
  forget_pairing();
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
  }
  post(Job::kScan);
}

bool request_update(const api::OtaRequest& request) {
  {
    Guard guard;
    if (token[0] == '\0' || (pending_jobs & job_bit(Job::kUpdate)) != 0 || update_running) {
      return false;
    }
    update_request = request;
  }
  post(Job::kUpdate);
  return true;
}

void set_inventory(const char* json) {
  {
    Guard guard;
    if (std::strcmp(json, inventory) == 0) {
      return;
    }
    std::snprintf(inventory, sizeof(inventory), "%s", json);
    inventory_sent = false;
  }
  post(Job::kHeartbeat);  // e.g. the IP after connecting: tell the server now
}

Snapshot snapshot() {
  Guard guard;
  return shared;
}

void url(char* out, size_t out_size) {
  Guard guard;
  std::snprintf(out, out_size, "%s", server_url);
}

bool updating() {
  Guard guard;
  return update_running;
}

bool restart_due() {
  Guard guard;
  return restart_after_update;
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
