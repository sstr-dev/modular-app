// The local page for people in the LAN (see server.h):
//   GET  /             status, no login
//   GET  /settings     PIN login; then Wi-Fi, server URL, unpair, restart
//   POST /login, /logout
//   POST /settings/wifi, /settings/server, /settings/unpair, /settings/restart
//        (need a session: otherwise back to the login)
// The PIN comes from the server (web/local_pin.h); sessions live in RAM.
#include <Arduino.h>
#include <esp_random.h>

#include <cstdio>
#include <string>

#include "api_core.h"
#include "net/backend.h"
#include "net/wifi.h"
#include "web/local_pin.h"
#include "web/routes.h"

namespace web {
namespace {

constexpr size_t kMaxStatusRows = 40;
constexpr uint32_t kStatusRefreshS = 10;
constexpr size_t kSessionRandomBytes = page::kSessionTokenBytes / 2;
constexpr char kDefaultTitle[] = "Spool station";

StatusRows status_rows = nullptr;
page::Sessions sessions;
page::LoginGuard login_guard;
uint32_t pin_generation = 0;

enum class Access { kOpen, kSession };

// A new or removed PIN ends all sessions.
void sync_sessions() {
  const uint32_t generation = local_pin::generation();
  if (generation != pin_generation) {
    sessions.clear();
    pin_generation = generation;
  }
}

void session_token(char* out, size_t out_size) {
  page::cookie_value(server().header("Cookie").c_str(), page::kSessionCookie, out, out_size);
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
  server().sendHeader("Location", location);
  server().sendHeader("Cache-Control", "no-store");
  server().send(303, "text/plain", "");
}

// Registers a page handler; kSession sends visitors without a session back
// to the login.
void page_route(const char* path, HTTPMethod method, void (*handler)(), Access access) {
  server().on(path, method, [handler, access] {
    if (access == Access::kSession && !logged_in()) {
      redirect("/settings?m=session");
      return;
    }
    handler();
  });
}

void send_html(const std::string& html) {
  WebServer& http = server();
  http.sendHeader("Cache-Control", "no-store");
  http.sendHeader("X-Frame-Options", "DENY");
  http.sendHeader("Content-Security-Policy",
                  "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                  "form-action 'self'; frame-ancestors 'none'");
  http.send(200, "text/html; charset=utf-8", html.c_str());
}

// Device name from the server, or the default title.
void page_title(char* out, size_t out_size) {
  const backend::Snapshot snapshot = backend::snapshot();
  std::snprintf(out, out_size, "%s", snapshot.name[0] != '\0' ? snapshot.name : kDefaultTitle);
}

void show_status() {
  page::Row rows[kMaxStatusRows];
  const size_t count = status_rows != nullptr ? status_rows(rows, kMaxStatusRows) : 0;
  char title[sizeof(backend::Snapshot::name)];
  page_title(title, sizeof(title));
  send_html(page::render_status(title, rows, count, kStatusRefreshS));
}

void show_settings() {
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
  settings.message = page::message_text(server().arg("m").c_str(), error);
  settings.message_error = error;
  settings.ssid = wifi::ssid();
  settings.server_url = url;
  settings.paired = backend::paired();
  send_html(page::render_settings(settings));
}

void login() {
  if (!local_pin::is_set()) {
    redirect("/settings");
    return;
  }
  if (login_guard.wait_ms(millis()) > 0) {
    redirect("/settings?m=locked");
    return;
  }
  if (!local_pin::verify(server().arg("pin").c_str())) {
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
  server().sendHeader("Set-Cookie", cookie);
  Serial.println("# page: logged in");
  redirect("/settings");
}

void logout() {
  char token[page::kSessionTokenBytes + 1];
  session_token(token, sizeof(token));
  sessions.remove(token);
  char cookie[80];
  std::snprintf(cookie, sizeof(cookie), "%s=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict",
                page::kSessionCookie);
  server().sendHeader("Set-Cookie", cookie);
  redirect("/settings?m=logged-out");
}

void save_wifi() {
  wifi::Credentials credentials;
  if (wifi::check_credentials(server().arg("ssid").c_str(), server().arg("password").c_str(),
                              credentials) != wifi::ParseError::kNone) {
    redirect("/settings?m=wifi-invalid");
    return;
  }
  connect_wifi_later(credentials);
  redirect("/settings?m=wifi");
}

void save_server_url() {
  char normalized[backend::kMaxUrlBytes + 1];
  if (backend::normalize_url(server().arg("url").c_str(), normalized, sizeof(normalized)) !=
      backend::UrlError::kNone) {
    redirect("/settings?m=server-invalid");
    return;
  }
  redirect(backend::set_url(normalized) ? "/settings?m=server" : "/settings?m=failed");
}

void unpair() {
  backend::unpair();  // also removes the PIN, which ends the session
  redirect("/settings?m=unpaired");
}

void restart() {
  restart_later();
  redirect("/settings?m=restart");
}

}  // namespace

void add_page_routes(StatusRows rows) {
  status_rows = rows;
  page_route("/", HTTP_GET, show_status, Access::kOpen);
  page_route("/settings", HTTP_GET, show_settings, Access::kOpen);
  page_route("/login", HTTP_POST, login, Access::kOpen);
  page_route("/logout", HTTP_POST, logout, Access::kOpen);
  page_route("/settings/wifi", HTTP_POST, save_wifi, Access::kSession);
  page_route("/settings/server", HTTP_POST, save_server_url, Access::kSession);
  page_route("/settings/unpair", HTTP_POST, unpair, Access::kSession);
  page_route("/settings/restart", HTTP_POST, restart, Access::kSession);
}

}  // namespace web
