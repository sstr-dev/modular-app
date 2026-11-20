#include <unity.h>

#include <cstring>
#include <string>

#include "backend_core.h"

using backend::LinkState;
using backend::PollResult;
using backend::UrlError;

void setUp() {}
void tearDown() {}

static UrlError normalize(const char* input, char* out) {
  return backend::normalize_url(input, out, backend::kMaxUrlBytes + 1);
}

static void test_url_normalized() {
  char url[backend::kMaxUrlBytes + 1] = "";
  TEST_ASSERT_TRUE(normalize("  http://10.0.0.5:8000/ ", url) == UrlError::kNone);
  TEST_ASSERT_EQUAL_STRING("http://10.0.0.5:8000", url);
  TEST_ASSERT_TRUE(normalize("http://farm.local:8000/api/v1/", url) == UrlError::kNone);
  TEST_ASSERT_EQUAL_STRING("http://farm.local:8000", url);
  TEST_ASSERT_TRUE(normalize("http://host/base", url) == UrlError::kNone);
  TEST_ASSERT_EQUAL_STRING("http://host/base", url);
  TEST_ASSERT_TRUE(normalize("https://farm.example.org/", url) == UrlError::kNone);
  TEST_ASSERT_EQUAL_STRING("https://farm.example.org", url);
  TEST_ASSERT_TRUE(backend::is_https(url));
  TEST_ASSERT_FALSE(backend::is_https("http://host"));
}

static void test_url_errors() {
  char url[backend::kMaxUrlBytes + 1] = "unchanged";
  TEST_ASSERT_TRUE(normalize("", url) == UrlError::kEmpty);
  TEST_ASSERT_TRUE(normalize(nullptr, url) == UrlError::kEmpty);
  TEST_ASSERT_TRUE(normalize("10.0.0.5:8000", url) == UrlError::kScheme);
  TEST_ASSERT_TRUE(normalize("ftp://host", url) == UrlError::kScheme);
  TEST_ASSERT_TRUE(normalize("https://", url) == UrlError::kHost);
  TEST_ASSERT_TRUE(normalize("https:///x", url) == UrlError::kHost);
  TEST_ASSERT_TRUE(normalize("http://", url) == UrlError::kHost);
  TEST_ASSERT_TRUE(normalize("http:///path", url) == UrlError::kHost);
  TEST_ASSERT_TRUE(normalize("http://:8000", url) == UrlError::kHost);
  TEST_ASSERT_TRUE(normalize("http://my host", url) == UrlError::kHost);
  const std::string long_url = "http://" + std::string(130, 'a');
  TEST_ASSERT_TRUE(normalize(long_url.c_str(), url) == UrlError::kLength);
  TEST_ASSERT_EQUAL_STRING("unchanged", url);
  TEST_ASSERT_TRUE(std::strlen(backend::url_error_text(UrlError::kScheme)) > 0);
}

static void test_parse_pairing_started() {
  const char json[] = R"({"pairing_id":"0b9a3c1e-1111-4222-8333-944455556666","secret":"s3cr3t",)"
                      R"("code":"012345","expires_at":"2026-11-19T20:00:00Z","poll_seconds":3})";
  backend::PairingStarted started;
  TEST_ASSERT_TRUE(backend::parse_pairing_started(json, sizeof(json) - 1, started));
  TEST_ASSERT_EQUAL_STRING("0b9a3c1e-1111-4222-8333-944455556666", started.pairing_id);
  TEST_ASSERT_EQUAL_STRING("s3cr3t", started.secret);
  TEST_ASSERT_EQUAL_STRING("012345", started.code);
  TEST_ASSERT_EQUAL_UINT32(3, started.poll_seconds);

  const char bad_code[] = R"({"pairing_id":"x","secret":"s","code":"12345"})";
  TEST_ASSERT_FALSE(backend::parse_pairing_started(bad_code, sizeof(bad_code) - 1, started));
  const char missing[] = R"({"pairing_id":"x","code":"123456"})";
  TEST_ASSERT_FALSE(backend::parse_pairing_started(missing, sizeof(missing) - 1, started));
  TEST_ASSERT_FALSE(backend::parse_pairing_started("not json", 8, started));
  TEST_ASSERT_EQUAL_STRING("012345", started.code);  // untouched on error
}

static void test_parse_poll() {
  char token[backend::kMaxTokenBytes + 1] = "";
  const char pending[] = R"({"status":"pending","device_id":null,"token":null})";
  TEST_ASSERT_TRUE(backend::parse_poll(pending, sizeof(pending) - 1, token, sizeof(token)) ==
                   PollResult::kPending);
  const char approved[] = R"({"status":"approved","device_id":"d","token":"dev.ab.cd"})";
  TEST_ASSERT_TRUE(backend::parse_poll(approved, sizeof(approved) - 1, token, sizeof(token)) ==
                   PollResult::kApproved);
  TEST_ASSERT_EQUAL_STRING("dev.ab.cd", token);
  const char no_token[] = R"({"status":"approved","token":null})";
  TEST_ASSERT_TRUE(backend::parse_poll(no_token, sizeof(no_token) - 1, token, sizeof(token)) ==
                   PollResult::kInvalid);
  char small[4];
  TEST_ASSERT_TRUE(backend::parse_poll(approved, sizeof(approved) - 1, small, sizeof(small)) ==
                   PollResult::kInvalid);
  TEST_ASSERT_TRUE(backend::parse_poll("{}", 2, token, sizeof(token)) == PollResult::kInvalid);
}

static void test_pin_hash() {
  const std::string hash(64, 'c');
  const std::string json =
      R"({"salt":"00ff00ff00ff00ff00ff00ff00ff00ff","hash":")" + hash + R"(","iterations":10000})";
  backend::PinHash pin;
  TEST_ASSERT_TRUE(backend::parse_pin_hash(json.c_str(), json.size(), pin));
  TEST_ASSERT_EQUAL_STRING("00ff00ff00ff00ff00ff00ff00ff00ff", pin.salt);
  TEST_ASSERT_EQUAL_STRING(hash.c_str(), pin.hash);
  TEST_ASSERT_EQUAL_UINT32(10000, pin.iterations);
  const char* bad[] = {
      R"({"salt":"0g","hash":"cc","iterations":10000})",
      R"({"salt":"abc","iterations":10000})",
      R"({"salt":"ab","hash":"cc","iterations":10000})",
      "[]",
  };
  for (const char* text : bad) {
    TEST_ASSERT_FALSE(backend::parse_pin_hash(text, std::strlen(text), pin));
  }
  const std::string few = R"({"salt":"ab","hash":")" + hash + R"(","iterations":10})";
  TEST_ASSERT_FALSE(backend::parse_pin_hash(few.c_str(), few.size(), pin));

  // In the pairing answer.
  const std::string approved =
      R"({"status":"approved","token":"dev.x.y","pin":{"salt":"ab","hash":")" + hash +
      R"(","iterations":10000}})";
  char token[32];
  bool has_pin = false;
  backend::PinHash from_poll;
  TEST_ASSERT_TRUE(backend::parse_poll(approved.c_str(), approved.size(), token, sizeof(token),
                                       &from_poll, &has_pin) == backend::PollResult::kApproved);
  TEST_ASSERT_TRUE(has_pin);
  TEST_ASSERT_EQUAL_STRING("ab", from_poll.salt);
  const char no_pin[] = R"({"status":"approved","token":"dev.x.y","pin":null})";
  TEST_ASSERT_TRUE(backend::parse_poll(no_pin, sizeof(no_pin) - 1, token, sizeof(token), &from_poll,
                                       &has_pin) == backend::PollResult::kApproved);
  TEST_ASSERT_FALSE(has_pin);
}

static void test_parse_heartbeat() {
  backend::HeartbeatReply reply;
  const char plain[] = R"({"device_id":"d","name":"Workshop station","heartbeat_seconds":30,)"
                       R"("server_time":"2026-11-19T20:00:00Z","token":null})";
  TEST_ASSERT_TRUE(backend::parse_heartbeat(plain, sizeof(plain) - 1, reply));
  TEST_ASSERT_EQUAL_UINT32(30, reply.heartbeat_seconds);
  TEST_ASSERT_FALSE(reply.has_token);
  TEST_ASSERT_EQUAL_STRING("Workshop station", reply.name);

  const char rotated[] = R"({"name":"S","heartbeat_seconds":1,"token":"dev.new.token"})";
  TEST_ASSERT_TRUE(backend::parse_heartbeat(rotated, sizeof(rotated) - 1, reply));
  TEST_ASSERT_TRUE(reply.has_token);
  TEST_ASSERT_EQUAL_STRING("dev.new.token", reply.token);
  TEST_ASSERT_EQUAL_UINT32(5, reply.heartbeat_seconds);  // floor
  TEST_ASSERT_EQUAL_UINT32(0, reply.server_epoch);
  TEST_ASSERT_FALSE(reply.has_command_key);
  TEST_ASSERT_FALSE(backend::parse_heartbeat("[", 1, reply));

  const std::string key(64, 'b');
  const std::string keyed =
      R"({"name":"S","server_epoch":1763582400,"command_key":")" + key + "\"}";
  TEST_ASSERT_TRUE(backend::parse_heartbeat(keyed.c_str(), keyed.size(), reply));
  TEST_ASSERT_EQUAL_UINT32(1763582400u, reply.server_epoch);
  TEST_ASSERT_TRUE(reply.has_command_key);
  TEST_ASSERT_EQUAL_STRING(key.c_str(), reply.command_key);
  const char short_key[] = R"({"name":"S","command_key":"abc"})";
  TEST_ASSERT_FALSE(backend::parse_heartbeat(short_key, sizeof(short_key) - 1, reply));
}

static void test_build_requests() {
  char body[128];
  TEST_ASSERT_TRUE(backend::build_pairing_request("station 0.1.0", body, sizeof(body)));
  TEST_ASSERT_EQUAL_STRING(R"({"kind":"station","firmware":"station 0.1.0"})", body);
  TEST_ASSERT_TRUE(backend::build_poll_request("abc", body, sizeof(body)));
  TEST_ASSERT_EQUAL_STRING(R"({"secret":"abc"})", body);
  TEST_ASSERT_TRUE(
      backend::build_heartbeat("station 0.1.0", -48, 42, 0, true, nullptr, body, sizeof(body)));
  TEST_ASSERT_EQUAL_STRING(
      R"({"firmware":"station 0.1.0","has_command_key":true,"rssi":-48,"uptime_s":42})", body);
  TEST_ASSERT_TRUE(backend::build_heartbeat("fw", 0, 1, 5000, false, "", body, sizeof(body)));
  TEST_ASSERT_EQUAL_STRING(
      R"({"firmware":"fw","has_command_key":false,"uptime_s":1,"free_heap":5000})", body);
  TEST_ASSERT_TRUE(backend::build_heartbeat("fw", 0, 1, 0, true, R"({"chip":"ESP32-S3","cores":2})",
                                            body, sizeof(body)));
  TEST_ASSERT_EQUAL_STRING(R"({"firmware":"fw","has_command_key":true,"uptime_s":1,)"
                           R"("inventory":{"chip":"ESP32-S3","cores":2}})",
                           body);
  TEST_ASSERT_FALSE(backend::build_heartbeat("fw", 0, 1, 0, true, "[1]", body, sizeof(body)));
  TEST_ASSERT_FALSE(backend::build_heartbeat("fw", 0, 1, 0, true, "{bad", body, sizeof(body)));
  TEST_ASSERT_TRUE(backend::build_heartbeat("fw", 0, 1, 0, true, nullptr, body, sizeof(body),
                                            "SHA-256 mismatch"));
  TEST_ASSERT_EQUAL_STRING(
      R"({"firmware":"fw","has_command_key":true,"update_error":"SHA-256 mismatch","uptime_s":1})",
      body);
  TEST_ASSERT_TRUE(backend::build_heartbeat("fw", 0, 1, 0, true, nullptr, body, sizeof(body), ""));
  TEST_ASSERT_EQUAL_STRING(R"({"firmware":"fw","has_command_key":true,"uptime_s":1})", body);
  char small[8];
  TEST_ASSERT_FALSE(
      backend::build_heartbeat("station 0.1.0", -48, 42, 0, true, nullptr, small, sizeof(small)));
}

static void test_backoff() {
  backend::Backoff backoff(60);
  const uint32_t expected[] = {2, 4, 8, 16, 32, 60, 60};
  for (uint32_t value : expected) {
    TEST_ASSERT_EQUAL_UINT32(value, backoff.next_s());
  }
  backoff.reset();
  TEST_ASSERT_EQUAL_UINT32(2, backoff.next_s());
}

static void test_status_line() {
  char line[37];
  backend::format_status_line(LinkState::kOnline, "", line, sizeof(line));
  TEST_ASSERT_EQUAL_STRING("Server: online", line);
  backend::format_status_line(LinkState::kOffline, "HTTP 500", line, sizeof(line));
  TEST_ASSERT_EQUAL_STRING("Server: offline (HTTP 500)", line);
  backend::format_status_line(LinkState::kNoUrl, nullptr, line, sizeof(line));
  TEST_ASSERT_EQUAL_STRING("Server: not set up", line);
  backend::format_status_line(LinkState::kUpdating, "42%", line, sizeof(line));
  TEST_ASSERT_EQUAL_STRING("Server: updating firmware (42%)", line);
  TEST_ASSERT_FALSE(backend::format_status_line(LinkState::kOnline, "", nullptr, 4));
}

static void test_scan_reply() {
  backend::ScanReply scan;
  const char spool[] =
      R"({"uid":"04A1B2C3D4E5F6","kind":"spool","title":"Prusament PLA Galaxy Black",)"
      R"("vendor":"Prusa","material":"PLA","color_hex":"#3D3E3D","remaining_g":742.4,)"
      R"("spool_id":7,"profile_id":null,"error":null})";
  TEST_ASSERT_TRUE(backend::parse_scan_reply(spool, sizeof(spool) - 1, scan));
  TEST_ASSERT_TRUE(scan.kind == backend::ScanKind::kSpool);
  TEST_ASSERT_EQUAL_STRING("04A1B2C3D4E5F6", scan.uid);
  TEST_ASSERT_EQUAL_STRING("Prusament PLA Galaxy Black", scan.title);
  TEST_ASSERT_TRUE(scan.has_color);
  TEST_ASSERT_EQUAL_HEX32(0x3D3E3D, scan.color_rgb);
  TEST_ASSERT_TRUE(scan.has_remaining);
  char detail[40];
  backend::format_scan_detail(scan, detail, sizeof(detail));
  TEST_ASSERT_EQUAL_STRING("PLA, 742 g left", detail);

  const char unknown[] =
      R"({"uid":"04A1","kind":"unknown","title":null,"material":null,"color_hex":null,)"
      R"("remaining_g":null})";
  TEST_ASSERT_TRUE(backend::parse_scan_reply(unknown, sizeof(unknown) - 1, scan));
  TEST_ASSERT_TRUE(scan.kind == backend::ScanKind::kUnknown);
  TEST_ASSERT_FALSE(scan.has_color);
  TEST_ASSERT_FALSE(scan.has_remaining);
  TEST_ASSERT_EQUAL_STRING("", scan.title);
  backend::format_scan_detail(scan, detail, sizeof(detail));
  TEST_ASSERT_EQUAL_STRING("", detail);

  const char profile[] = R"({"uid":"04A1","kind":"profile","title":"PETG","material":"PETG"})";
  TEST_ASSERT_TRUE(backend::parse_scan_reply(profile, sizeof(profile) - 1, scan));
  backend::format_scan_detail(scan, detail, sizeof(detail));
  TEST_ASSERT_EQUAL_STRING("PETG", detail);

  const char odd[] = R"({"uid":"04A1","kind":"new-kind"})";
  TEST_ASSERT_FALSE(backend::parse_scan_reply(odd, sizeof(odd) - 1, scan));
  TEST_ASSERT_FALSE(backend::parse_scan_reply("{}", 2, scan));

  char body[64];
  TEST_ASSERT_TRUE(backend::build_scan_request("04A1B2C3", body, sizeof(body)));
  TEST_ASSERT_EQUAL_STRING(R"({"uid":"04A1B2C3"})", body);
}

static void test_ascii_and_colors() {
  char text[33];
  backend::to_ascii(
      "Gr\xC3\xBCn \xC3\x9F \xC3\x84rger \xE2\x82\xAC"
      "5",
      text, sizeof(text));
  TEST_ASSERT_EQUAL_STRING("Gruen ss Aerger ?5", text);
  backend::to_ascii(nullptr, text, sizeof(text));
  TEST_ASSERT_EQUAL_STRING("", text);
  char small[5];
  backend::to_ascii("\xC3\xA4\xC3\xA4\xC3\xA4", small, sizeof(small));
  TEST_ASSERT_EQUAL_STRING("aeae", small);

  uint32_t rgb = 0;
  TEST_ASSERT_TRUE(backend::parse_hex_color("#FF8800", rgb));
  TEST_ASSERT_EQUAL_HEX32(0xFF8800, rgb);
  TEST_ASSERT_TRUE(backend::parse_hex_color("#ff8800", rgb));
  TEST_ASSERT_FALSE(backend::parse_hex_color("FF8800", rgb));
  TEST_ASSERT_FALSE(backend::parse_hex_color("#FF88", rgb));
  TEST_ASSERT_FALSE(backend::parse_hex_color("#GG8800", rgb));
  TEST_ASSERT_FALSE(backend::parse_hex_color(nullptr, rgb));
  TEST_ASSERT_EQUAL_HEX16(0xF800, backend::rgb565(0xFF0000));
  TEST_ASSERT_EQUAL_HEX16(0x07E0, backend::rgb565(0x00FF00));
  TEST_ASSERT_EQUAL_HEX16(0xFFFF, backend::rgb565(0xFFFFFF));
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_url_normalized);
  RUN_TEST(test_url_errors);
  RUN_TEST(test_parse_pairing_started);
  RUN_TEST(test_parse_poll);
  RUN_TEST(test_parse_heartbeat);
  RUN_TEST(test_pin_hash);
  RUN_TEST(test_build_requests);
  RUN_TEST(test_backoff);
  RUN_TEST(test_status_line);
  RUN_TEST(test_scan_reply);
  RUN_TEST(test_ascii_and_colors);
  return UNITY_END();
}
