#include "web/server.h"

#include <Arduino.h>
#include <WiFi.h>
#include <mbedtls/md.h>

#include <cstring>

#include "api_core.h"
#include "net/backend.h"
#include "net/wifi.h"
#include "nfc_core.h"
#include "web/routes.h"

namespace web {
namespace {

constexpr size_t kMaxPrefixBytes = 192;
constexpr size_t kAnswerBytes = 2 * nfc::kMaxTagBytes + 256;
constexpr uint32_t kApplyDelayMs = 500;  // let the answer reach the browser first

WebServer http_server(api::kPort);
bool started = false;
StatusRows rows = nullptr;
api::ReplayGuard replay_guard;
char answer[kAnswerBytes];  // loop task only

enum class Pending { kNone, kWifi, kRestart };
Pending pending = Pending::kNone;
wifi::Credentials pending_wifi;
uint32_t pending_at_ms = 0;

// hex HMAC-SHA256(key, prefix + body); false if mbedtls failed.
bool sign(const uint8_t* key, const char* prefix, size_t prefix_length, const char* body,
          size_t body_length, char* out_hex) {
  uint8_t mac[32];
  mbedtls_md_context_t context;
  mbedtls_md_init(&context);
  const bool ok =
      mbedtls_md_setup(&context, mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), 1) == 0 &&
      mbedtls_md_hmac_starts(&context, key, api::kKeyBytes) == 0 &&
      mbedtls_md_hmac_update(&context, reinterpret_cast<const uint8_t*>(prefix), prefix_length) ==
          0 &&
      mbedtls_md_hmac_update(&context, reinterpret_cast<const uint8_t*>(body), body_length) == 0 &&
      mbedtls_md_hmac_finish(&context, mac) == 0;
  mbedtls_md_free(&context);
  if (ok) {
    api::to_hex(mac, sizeof(mac), out_hex);
  }
  return ok;
}

// Sends `body` with the answer signature (when the station has a key and the
// request named a nonce; the server rejects anything else).
void signed_reply(int status, const char* body) {
  uint8_t key[api::kKeyBytes];
  const String nonce = http_server.header(api::kNonceHeader);
  if (backend::command_key(key) && nonce.length() > 0) {
    char prefix[kMaxPrefixBytes];
    char signature[api::kSignatureHexBytes + 1];
    const size_t length = api::answer_prefix(status, nonce.c_str(), prefix, sizeof(prefix));
    if (length > 0 && sign(key, prefix, length, body, std::strlen(body), signature)) {
      http_server.sendHeader(api::kSignatureHeader, signature);
    }
  }
  http_server.send(status, "application/json", body);
}

void signed_error(int status, const char* message) {
  signed_reply(api_error(status, message, answer, sizeof(answer)), answer);
}

// Checks signature, time and nonce of the current request; answers itself
// if they do not fit.
bool authorized() {
  uint8_t key[api::kKeyBytes];
  if (!backend::command_key(key)) {
    signed_error(503, "The station has no command key yet");
    return false;
  }
  const String time = http_server.header(api::kTimeHeader);
  const String nonce = http_server.header(api::kNonceHeader);
  const String given = http_server.header(api::kSignatureHeader);
  const String& body = http_server.arg("plain");
  const char* method = http_server.method() == HTTP_POST ? "POST" : "GET";
  char prefix[kMaxPrefixBytes];
  char expected[api::kSignatureHexBytes + 1];
  const size_t length = api::request_prefix(method, http_server.uri().c_str(), time.c_str(),
                                            nonce.c_str(), prefix, sizeof(prefix));
  if (length == 0 || !sign(key, prefix, length, body.c_str(), body.length(), expected) ||
      !api::same_signature(given.c_str(), expected)) {
    Serial.printf("# api: %s rejected (bad signature)\n", http_server.uri().c_str());
    signed_error(401, "Bad signature");
    return false;
  }
  const api::Reject reason =
      replay_guard.check(time.c_str(), nonce.c_str(), backend::server_clock(), millis());
  if (reason != api::Reject::kNone) {
    Serial.printf("# api: %s rejected (%s)\n", http_server.uri().c_str(), api::reject_text(reason));
    signed_error(401, api::reject_text(reason));
    return false;
  }
  return true;
}

void run_pending() {
  if (pending == Pending::kNone || millis() - pending_at_ms < kApplyDelayMs) {
    return;
  }
  const Pending action = pending;
  pending = Pending::kNone;
  if (action == Pending::kWifi) {
    wifi::save(pending_wifi);
    pending_wifi = wifi::Credentials{};
  } else {
    Serial.println("# page: restart");
    Serial.flush();
    ESP.restart();
  }
}

void start() {
  static const char* headers[] = {api::kTimeHeader, api::kNonceHeader, api::kSignatureHeader,
                                  "Cookie"};
  http_server.collectHeaders(headers, sizeof(headers) / sizeof(headers[0]));
  add_page_routes(rows);
  add_api_routes();
  // Unknown paths: a signed 404, so the server can tell "old firmware" apart.
  http_server.onNotFound([] { signed_error(404, "Not found"); });
  http_server.begin();
  started = true;
  Serial.printf("# api: listening on http://%s:%u\n", WiFi.localIP().toString().c_str(),
                api::kPort);
}

}  // namespace

WebServer& server() { return http_server; }

void api_route(const char* path, ApiHandler handler) {
  http_server.on(path, HTTP_POST, [handler] {
    if (!authorized()) {
      return;
    }
    const int status = handler(http_server.arg("plain"), answer, sizeof(answer));
    signed_reply(status, answer);
  });
}

int api_error(int status, const char* message, char* out, size_t out_size) {
  api::build_error(message, out, out_size);
  return status;
}

void restart_later() {
  pending = Pending::kRestart;
  pending_at_ms = millis();
}

void connect_wifi_later(const wifi::Credentials& credentials) {
  pending_wifi = credentials;
  pending = Pending::kWifi;
  pending_at_ms = millis();
}

void begin(StatusRows status_rows) { rows = status_rows; }

void poll() {
  run_pending();
  if (!started) {
    if (WiFi.status() != WL_CONNECTED) {
      return;
    }
    start();
  }
  http_server.handleClient();
}

}  // namespace web
