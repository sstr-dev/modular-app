#include <unity.h>

#include <string>

#include "page_core.h"

using page::LoginGuard;
using page::Sessions;

void setUp() {}
void tearDown() {}

static bool contains(const std::string& text, const char* part) {
  return text.find(part) != std::string::npos;
}

static void test_escape() {
  std::string out;
  page::append_escaped(out, "<a href=\"x\">Tom & Jerry's</a>");
  TEST_ASSERT_EQUAL_STRING("&lt;a href=&quot;x&quot;&gt;Tom &amp; Jerry&#39;s&lt;/a&gt;",
                           out.c_str());
  page::append_escaped(out, nullptr);
}

static void test_login_guard() {
  LoginGuard guard;
  for (int i = 0; i < 4; ++i) {
    guard.failed(1000);
    TEST_ASSERT_EQUAL_UINT32(0, guard.wait_ms(1000));
  }
  guard.failed(1000);  // fifth wrong PIN: locked for a minute
  TEST_ASSERT_EQUAL_UINT32(60000, guard.wait_ms(1000));
  TEST_ASSERT_EQUAL_UINT32(1000, guard.wait_ms(60000));
  TEST_ASSERT_EQUAL_UINT32(0, guard.wait_ms(61000));
  guard.failed(61000);  // doubles
  TEST_ASSERT_EQUAL_UINT32(120000, guard.wait_ms(61000));
  for (int i = 0; i < 10; ++i) {
    guard.failed(61000);
  }
  TEST_ASSERT_EQUAL_UINT32(page::kMaxLockMs, guard.wait_ms(61000));
  guard.succeeded();
  TEST_ASSERT_EQUAL_UINT32(0, guard.wait_ms(61000));
  // millis() wrap
  LoginGuard wrapped;
  for (int i = 0; i < 5; ++i) {
    wrapped.failed(0xFFFFFF00u);
  }
  TEST_ASSERT_EQUAL_UINT32(60000 - 0x200, wrapped.wait_ms(0x100u));
}

static void test_sessions() {
  Sessions sessions;
  const std::string a(32, 'a');
  const std::string b(32, 'b');
  sessions.add(a.c_str(), 0);
  TEST_ASSERT_TRUE(sessions.touch(a.c_str(), 1000));
  TEST_ASSERT_FALSE(sessions.touch(b.c_str(), 1000));
  TEST_ASSERT_FALSE(sessions.touch("aaaa", 1000));
  TEST_ASSERT_FALSE(sessions.touch(nullptr, 1000));
  // Idle timeout counts from the last use.
  TEST_ASSERT_TRUE(sessions.touch(a.c_str(), 1000 + page::kSessionIdleMs));
  TEST_ASSERT_FALSE(sessions.touch(a.c_str(), 2002 + 2 * page::kSessionIdleMs));
  // Full: the least recently used slot is replaced.
  for (char c = 'c'; c < 'c' + static_cast<char>(page::kMaxSessions); ++c) {
    sessions.add(std::string(32, c).c_str(), static_cast<uint32_t>(c));
  }
  sessions.add(b.c_str(), 500);
  TEST_ASSERT_FALSE(sessions.touch(std::string(32, 'c').c_str(), 600));
  TEST_ASSERT_TRUE(sessions.touch(std::string(32, 'd').c_str(), 600));
  TEST_ASSERT_TRUE(sessions.touch(b.c_str(), 600));
  sessions.remove(b.c_str());
  TEST_ASSERT_FALSE(sessions.touch(b.c_str(), 600));
  sessions.clear();
  TEST_ASSERT_FALSE(sessions.touch(std::string(32, 'd').c_str(), 600));
}

static void test_cookie_value() {
  char out[40];
  page::cookie_value("theme=dark; sid=abc123; x=1", "sid", out, sizeof(out));
  TEST_ASSERT_EQUAL_STRING("abc123", out);
  page::cookie_value("sid=first", "sid", out, sizeof(out));
  TEST_ASSERT_EQUAL_STRING("first", out);
  page::cookie_value("xsid=no; sidx=no", "sid", out, sizeof(out));
  TEST_ASSERT_EQUAL_STRING("", out);
  page::cookie_value("sid=waytoolongforthebuffer", "sid", out, 8);
  TEST_ASSERT_EQUAL_STRING("", out);
  page::cookie_value(nullptr, "sid", out, sizeof(out));
  TEST_ASSERT_EQUAL_STRING("", out);
}

static void test_status_page() {
  const page::Row rows[] = {
      {"Wi-Fi", nullptr},
      {"Network", "<Home>"},
      {"IP", "10.0.0.5"},
      {"Server", nullptr},
      {"State", "online"},
  };
  const std::string html = page::render_status("Bench & co", rows, 5, 10);
  TEST_ASSERT_TRUE(contains(html, "<title>Bench &amp; co</title>"));
  TEST_ASSERT_TRUE(contains(html, "http-equiv=\"refresh\" content=\"10\""));
  TEST_ASSERT_TRUE(contains(html, "<h2>Wi-Fi</h2><table><tr><td>Network</td><td>&lt;Home&gt;"));
  TEST_ASSERT_TRUE(contains(html, "</table><h2>Server</h2>"));
  TEST_ASSERT_TRUE(contains(html, "</table></body></html>"));
  TEST_ASSERT_FALSE(contains(page::render_status("x", rows, 0, 0), "refresh"));
}

static void test_settings_page() {
  page::Settings settings;
  settings.title = "Station";
  TEST_ASSERT_TRUE(contains(page::render_settings(settings), "No PIN is set"));

  settings.pin_set = true;
  std::string html = page::render_settings(settings);
  TEST_ASSERT_TRUE(contains(html, "action=\"/login\""));
  TEST_ASSERT_FALSE(contains(html, "/settings/wifi"));
  settings.locked_s = 42;
  TEST_ASSERT_TRUE(contains(page::render_settings(settings), "Try again in 42 s"));

  settings.logged_in = true;
  settings.ssid = "Home\"Net";
  settings.server_url = "https://farm.example.com";
  settings.message = "Saved <ok>";
  html = page::render_settings(settings);
  TEST_ASSERT_TRUE(contains(html, "value=\"Home&quot;Net\""));
  TEST_ASSERT_TRUE(contains(html, "value=\"https://farm.example.com\""));
  TEST_ASSERT_TRUE(contains(html, "<p class=\"msg\">Saved &lt;ok&gt;</p>"));
  TEST_ASSERT_FALSE(contains(html, "/settings/unpair"));  // not paired
  TEST_ASSERT_TRUE(contains(html, "/settings/restart"));
  TEST_ASSERT_FALSE(contains(html, "password\" value"));  // never echoes the password
  settings.paired = true;
  settings.message_error = true;
  html = page::render_settings(settings);
  TEST_ASSERT_TRUE(contains(html, "/settings/unpair"));
  TEST_ASSERT_TRUE(contains(html, "msg err"));
}

static void test_message_text() {
  bool error = false;
  TEST_ASSERT_EQUAL_STRING("Wrong PIN.", page::message_text("pin", error));
  TEST_ASSERT_TRUE(error);
  TEST_ASSERT_EQUAL_STRING("Server URL saved.", page::message_text("server", error));
  TEST_ASSERT_FALSE(error);
  TEST_ASSERT_EQUAL_STRING("", page::message_text("<script>", error));
  TEST_ASSERT_EQUAL_STRING("", page::message_text(nullptr, error));
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_escape);
  RUN_TEST(test_login_guard);
  RUN_TEST(test_sessions);
  RUN_TEST(test_cookie_value);
  RUN_TEST(test_status_page);
  RUN_TEST(test_settings_page);
  RUN_TEST(test_message_text);
  return UNITY_END();
}
