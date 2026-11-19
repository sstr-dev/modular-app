#include "station_api.h"

#include <Arduino.h>
#include <WebServer.h>
#include <WiFi.h>
#include <esp_random.h>
#include <mbedtls/md.h>

#include <cstdio>
#include <cstring>
#include <string>

#include "api_core.h"
#include "backend_link.h"
#include "local_pin.h"
#include "nfc_reader.h"
#include "wifi_link.h"

namespace station_api {
namespace {

constexpr uint32_t kReadWaitMs = 2000;
constexpr size_t kMaxPrefixBytes = 192;
constexpr size_t kAnswerBytes = 2 * nfc::kMaxTagBytes + 256;

constexpr size_t kMaxStatusRows = 40;
constexpr uint32_t kStatusRefreshS = 10;
constexpr uint32_t kApplyDelayMs = 500;  // let the redirect reach the browser first
constexpr size_t kSessionRandomBytes = page::kSessionTokenBytes / 2;
constexpr char kDefaultTitle[] = "Spool station";

WebServer server(api::kPort);
bool started = false;
api::ReplayGuard replay_guard;
char answer[kAnswerBytes];  // loop task only
StatusRows status_rows = nullptr;

page::Sessions sessions;
page::LoginGuard login_guard;
uint32_t pin_generation = 0;

// Actions that cut the connection run after the answer was sent.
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
void reply(int status, const char* body) {
  uint8_t key[api::kKeyBytes];
  const String nonce = server.header(api::kNonceHeader);
  if (backend::command_key(key) && nonce.length() > 0) {
    char prefix[kMaxPrefixBytes];
    char signature[api::kSignatureHexBytes + 1];
    const size_t length = api::answer_prefix(status, nonce.c_str(), prefix, sizeof(prefix));
    if (length > 0 && sign(key, prefix, length, body, std::strlen(body), signature)) {
      server.sendHeader(api::kSignatureHeader, signature);
    }
  }
  server.send(status, "application/json", body);
}

void reply_error(int status, const char* message) {
  api::build_error(message, answer, sizeof(answer));
  reply(status, answer);
}

// Checks signature, time and nonce of the current request.
bool authorized() {
  uint8_t key[api::kKeyBytes];
  if (!backend::command_key(key)) {
    reply_error(503, "The station has no command key yet");
    return false;
  }
  const String time = server.header(api::kTimeHeader);
  const String nonce = server.header(api::kNonceHeader);
  const String given = server.header(api::kSignatureHeader);
  const String& body = server.arg("plain");
  const String method = server.method() == HTTP_POST ? "POST" : "GET";
  char prefix[kMaxPrefixBytes];
  char expected[api::kSignatureHexBytes + 1];
  const size_t length = api::request_prefix(method.c_str(), server.uri().c_str(), time.c_str(),
                                            nonce.c_str(), prefix, sizeof(prefix));
  if (length == 0 || !sign(key, prefix, length, body.c_str(), body.length(), expected) ||
      !api::same_signature(given.c_str(), expected)) {
    Serial.printf("# api: %s rejected (bad signature)\n", server.uri().c_str());
    reply_error(401, "Bad signature");
    return false;
  }
  const api::Reject reason =
      replay_guard.check(time.c_str(), nonce.c_str(), backend::server_clock(), millis());
  if (reason != api::Reject::kNone) {
    Serial.printf("# api: %s rejected (%s)\n", server.uri().c_str(), api::reject_text(reason));
    reply_error(401, api::reject_text(reason));
    return false;
  }
  return true;
}

void handle_nfc_read() {
  if (!authorized()) {
    return;
  }
  static nfc::TagMemory tag;  // ~1 KB, loop task only
  const char* error = "";
  if (!nfc::read_tag(tag, kReadWaitMs, &error)) {
    Serial.printf("# api: nfc read failed (%s)\n", error);
    reply_error(409, error);
    return;
  }
  char uid[nfc::kUidTextSize];
  nfc::format_uid(tag.uid, uid, sizeof(uid));
  api::TagRead read;
  read.uid = uid;
  read.tag_type = tag.tag_type;
  read.type2 = tag.type2;
  read.memory = tag.bytes;
  read.length = tag.length;
  read.reader = nfc::reader_info();
  if (!api::build_read_answer(read, answer, sizeof(answer))) {
    reply_error(500, "Answer too large");
    return;
  }
  Serial.printf("# api: nfc read %s (%s, %u bytes)\n", uid, tag.tag_type,
                static_cast<unsigned>(tag.length));
  reply(200, answer);
}

void handle_set_pin() {
  if (!authorized()) {
    return;
  }
  const String& body = server.arg("plain");
  backend::PinHash pin;
  if (!backend::parse_pin_hash(body.c_str(), body.length(), pin)) {
    reply_error(422, "Invalid PIN hash");
    return;
  }
  if (!local_pin::set(pin)) {
    reply_error(500, "Could not store the PIN");
    return;
  }
  reply(200, "{\"ok\":true}");
}

void handle_not_found() { reply_error(404, "Not found"); }

// Local page ------------------------------------------------------------------

// A new or removed PIN ends all sessions.
void sync_sessions() {
  const uint32_t generation = local_pin::generation();
  if (generation != pin_generation) {
    sessions.clear();
    pin_generation = generation;
  }
}

void session_token(char* out, size_t out_size) {
  page::cookie_value(server.header("Cookie").c_str(), page::kSessionCookie, out, out_size);
}

bool logged_in() {
  sync_sessions();
  if (!local_pin::is_set()) {
    return false;
  }
  char token[page::kSessionTokenBytes + 1];
  session_token(token, sizeof(token));
  return token[0] != '\0' && sessions.touch(token, millis());
}

void redirect(const char* location) {
  server.sendHeader("Location", location);
  server.sendHeader("Cache-Control", "no-store");
  server.send(303, "text/plain", "");
}

void send_html(const std::string& html) {
  server.sendHeader("Cache-Control", "no-store");
  server.sendHeader("X-Frame-Options", "DENY");
  server.sendHeader("Content-Security-Policy",
                    "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                    "form-action 'self'; frame-ancestors 'none'");
  server.send(200, "text/html; charset=utf-8", html.c_str());
}

// Device name from the server, or the default title.
void page_title(char* out, size_t out_size) {
  const backend::Snapshot snapshot = backend::snapshot();
  std::snprintf(out, out_size, "%s", snapshot.name[0] != '\0' ? snapshot.name : kDefaultTitle);
}

void handle_status() {
  page::Row rows[kMaxStatusRows];
  const size_t count = status_rows != nullptr ? status_rows(rows, kMaxStatusRows) : 0;
  char title[sizeof(backend::Snapshot::name)];
  page_title(title, sizeof(title));
  send_html(page::render_status(title, rows, count, kStatusRefreshS));
}

void handle_settings() {
  char title[sizeof(backend::Snapshot::name)];
  page_title(title, sizeof(title));
  char url[backend::kMaxUrlBytes + 1];
  backend::url(url, sizeof(url));
  page::Settings settings;
  settings.title = title;
  settings.pin_set = local_pin::is_set();
  settings.logged_in = logged_in();
  settings.locked_s = (login_guard.wait_ms(millis()) + 999) / 1000;
  bool error = false;
  settings.message = page::message_text(server.arg("m").c_str(), error);
  settings.message_error = error;
  settings.ssid = wifi::ssid();
  settings.server_url = url;
  settings.paired = backend::paired();
  send_html(page::render_settings(settings));
}

void handle_login() {
  if (!local_pin::is_set()) {
    redirect("/settings");
    return;
  }
  if (login_guard.wait_ms(millis()) > 0) {
    redirect("/settings?m=locked");
    return;
  }
  if (!local_pin::verify(server.arg("pin").c_str())) {
    login_guard.failed(millis());
    Serial.println("# page: wrong PIN");
    redirect(login_guard.wait_ms(millis()) > 0 ? "/settings?m=locked" : "/settings?m=pin");
    return;
  }
  login_guard.succeeded();
  sync_sessions();
  uint8_t random[kSessionRandomBytes];
  esp_fill_random(random, sizeof(random));
  char token[page::kSessionTokenBytes + 1];
  api::to_hex(random, sizeof(random), token);
  sessions.add(token, millis());
  char cookie[96];
  std::snprintf(cookie, sizeof(cookie), "%s=%s; Path=/; HttpOnly; SameSite=Strict",
                page::kSessionCookie, token);
  server.sendHeader("Set-Cookie", cookie);
  Serial.println("# page: logged in");
  redirect("/settings");
}

void handle_logout() {
  char token[page::kSessionTokenBytes + 1];
  session_token(token, sizeof(token));
  sessions.remove(token);
  char cookie[80];
  std::snprintf(cookie, sizeof(cookie), "%s=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict",
                page::kSessionCookie);
  server.sendHeader("Set-Cookie", cookie);
  redirect("/settings?m=logged-out");
}

// Settings changes need a session; otherwise back to the login.
bool require_session() {
  if (logged_in()) {
    return true;
  }
  redirect("/settings?m=session");
  return false;
}

void handle_wifi() {
  if (!require_session()) {
    return;
  }
  wifi::Credentials credentials;
  if (wifi::check_credentials(server.arg("ssid").c_str(), server.arg("password").c_str(),
                              credentials) != wifi::ParseError::kNone) {
    redirect("/settings?m=wifi-invalid");
    return;
  }
  pending_wifi = credentials;
  pending = Pending::kWifi;
  pending_at_ms = millis();
  redirect("/settings?m=wifi");
}

void handle_server_url() {
  if (!require_session()) {
    return;
  }
  char normalized[backend::kMaxUrlBytes + 1];
  if (backend::normalize_url(server.arg("url").c_str(), normalized, sizeof(normalized)) !=
      backend::UrlError::kNone) {
    redirect("/settings?m=server-invalid");
    return;
  }
  redirect(backend::set_url(normalized) ? "/settings?m=server" : "/settings?m=failed");
}

void handle_unpair() {
  if (!require_session()) {
    return;
  }
  backend::unpair();  // also removes the PIN, which ends the session
  redirect("/settings?m=unpaired");
}

void handle_restart() {
  if (!require_session()) {
    return;
  }
  pending = Pending::kRestart;
  pending_at_ms = millis();
  redirect("/settings?m=restart");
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

}  // namespace

void begin(StatusRows rows) { status_rows = rows; }

void poll() {
  run_pending();
  if (!started) {
    if (WiFi.status() != WL_CONNECTED) {
      return;
    }
    static const char* headers[] = {api::kTimeHeader, api::kNonceHeader, api::kSignatureHeader,
                                    "Cookie"};
    server.collectHeaders(headers, sizeof(headers) / sizeof(headers[0]));
    server.on("/", HTTP_GET, handle_status);
    server.on("/settings", HTTP_GET, handle_settings);
    server.on("/login", HTTP_POST, handle_login);
    server.on("/logout", HTTP_POST, handle_logout);
    server.on("/settings/wifi", HTTP_POST, handle_wifi);
    server.on("/settings/server", HTTP_POST, handle_server_url);
    server.on("/settings/unpair", HTTP_POST, handle_unpair);
    server.on("/settings/restart", HTTP_POST, handle_restart);
    server.on("/api/v1/nfc/read", HTTP_POST, handle_nfc_read);
    server.on("/api/v1/pin", HTTP_POST, handle_set_pin);
    server.onNotFound(handle_not_found);
    server.begin();
    started = true;
    Serial.printf("# api: listening on http://%s:%u\n", WiFi.localIP().toString().c_str(),
                  api::kPort);
  }
  server.handleClient();
}

}  // namespace station_api
