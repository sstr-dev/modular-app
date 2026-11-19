#include <unity.h>

#include <string>

#include "wifi_core.h"

using wifi::Credentials;
using wifi::ParseError;

void setUp() {}
void tearDown() {}

static ParseError parse(const char* args, Credentials& out) {
  return wifi::parse_credentials(args, out);
}

static void test_ssid_and_password() {
  Credentials c;
  TEST_ASSERT_TRUE(parse("HomeNet secret123", c) == ParseError::kNone);
  TEST_ASSERT_EQUAL_STRING("HomeNet", c.ssid);
  TEST_ASSERT_EQUAL_STRING("secret123", c.password);
}

static void test_ssid_only_is_open_network() {
  Credentials c;
  TEST_ASSERT_TRUE(parse("  Cafe  ", c) == ParseError::kNone);
  TEST_ASSERT_EQUAL_STRING("Cafe", c.ssid);
  TEST_ASSERT_EQUAL_STRING("", c.password);
}

static void test_quoted_arguments_with_spaces_and_escapes() {
  Credentials c;
  TEST_ASSERT_TRUE(parse("\"My Home Net\" \"pass with \\\"quote\\\" and \\\\\"", c) ==
                   ParseError::kNone);
  TEST_ASSERT_EQUAL_STRING("My Home Net", c.ssid);
  TEST_ASSERT_EQUAL_STRING("pass with \"quote\" and \\", c.password);
}

static void test_backslash_outside_escape_is_kept() {
  Credentials c;
  TEST_ASSERT_TRUE(parse("net a\\b\\cdefgh", c) == ParseError::kNone);
  TEST_ASSERT_EQUAL_STRING("a\\b\\cdefgh", c.password);
}

static void test_errors() {
  Credentials c;
  TEST_ASSERT_TRUE(parse("", c) == ParseError::kMissingSsid);
  TEST_ASSERT_TRUE(parse("   ", c) == ParseError::kMissingSsid);
  TEST_ASSERT_TRUE(parse(nullptr, c) == ParseError::kMissingSsid);
  TEST_ASSERT_TRUE(parse("My Home Net", c) == ParseError::kTooManyArguments);  // unquoted spaces
  TEST_ASSERT_TRUE(parse("a b c", c) == ParseError::kTooManyArguments);
  TEST_ASSERT_TRUE(parse("net short", c) == ParseError::kPasswordLength);
  TEST_ASSERT_TRUE(parse("net password1 extra", c) == ParseError::kTooManyArguments);
  TEST_ASSERT_TRUE(parse("\"open quote", c) == ParseError::kUnterminatedQuote);
  TEST_ASSERT_TRUE(parse("net \"abc", c) == ParseError::kUnterminatedQuote);
  TEST_ASSERT_TRUE(parse("\"a\"b pass1234", c) == ParseError::kUnterminatedQuote);
  TEST_ASSERT_TRUE(parse("\"\" pass1234", c) == ParseError::kSsidLength);
  TEST_ASSERT_EQUAL_STRING("", c.ssid);  // untouched on error
}

static void test_length_limits() {
  Credentials c;
  const std::string ssid32(32, 's');
  const std::string ssid33(33, 's');
  TEST_ASSERT_TRUE(parse((ssid32 + " 12345678").c_str(), c) == ParseError::kNone);
  TEST_ASSERT_EQUAL_STRING(ssid32.c_str(), c.ssid);
  TEST_ASSERT_TRUE(parse((ssid33 + " 12345678").c_str(), c) == ParseError::kSsidLength);
  TEST_ASSERT_TRUE(parse("net 1234567", c) == ParseError::kPasswordLength);
  TEST_ASSERT_TRUE(parse(("net " + std::string(63, 'p')).c_str(), c) == ParseError::kNone);
  TEST_ASSERT_TRUE(parse(("net " + std::string(64, 'p')).c_str(), c) ==
                   ParseError::kPasswordLength);  // 64 characters only as hex PSK
  const std::string psk(64, 'a');
  TEST_ASSERT_TRUE(parse(("net " + psk).c_str(), c) == ParseError::kNone);
  TEST_ASSERT_EQUAL_STRING(psk.c_str(), c.password);
  TEST_ASSERT_TRUE(parse(("net " + std::string(200, 'a')).c_str(), c) ==
                   ParseError::kPasswordLength);
}

static void test_error_texts() {
  TEST_ASSERT_EQUAL_STRING("", wifi::parse_error_text(ParseError::kNone));
  TEST_ASSERT_TRUE(std::string(wifi::parse_error_text(ParseError::kSsidLength)).size() > 0);
}

static void test_status_line() {
  char line[37];
  TEST_ASSERT_TRUE(
      wifi::format_status_line(wifi::LinkState::kNotConfigured, nullptr, line, sizeof(line)));
  TEST_ASSERT_EQUAL_STRING("Wi-Fi: not set up", line);
  wifi::format_status_line(wifi::LinkState::kConnecting, "HomeNet", line, sizeof(line));
  TEST_ASSERT_EQUAL_STRING("Wi-Fi: HomeNet...", line);
  wifi::format_status_line(wifi::LinkState::kConnected, "192.168.1.20", line, sizeof(line));
  TEST_ASSERT_EQUAL_STRING("Wi-Fi: 192.168.1.20", line);
  // A 32-byte SSID is cut to the line width.
  const std::string ssid(32, 's');
  wifi::format_status_line(wifi::LinkState::kConnecting, ssid.c_str(), line, sizeof(line));
  TEST_ASSERT_EQUAL_UINT(36, std::string(line).size());
  TEST_ASSERT_FALSE(wifi::format_status_line(wifi::LinkState::kConnected, "x", nullptr, 4));
  TEST_ASSERT_FALSE(wifi::format_status_line(wifi::LinkState::kConnected, "x", line, 0));
}

static void test_check_credentials() {
  Credentials c;
  TEST_ASSERT_TRUE(wifi::check_credentials("Home Net", "secret123", c) == ParseError::kNone);
  TEST_ASSERT_EQUAL_STRING("Home Net", c.ssid);
  TEST_ASSERT_EQUAL_STRING("secret123", c.password);
  TEST_ASSERT_TRUE(wifi::check_credentials("Open", "", c) == ParseError::kNone);
  TEST_ASSERT_EQUAL_STRING("", c.password);
  TEST_ASSERT_TRUE(wifi::check_credentials("", "secret123", c) == ParseError::kSsidLength);
  TEST_ASSERT_TRUE(wifi::check_credentials(std::string(33, 'a').c_str(), "", c) ==
                   ParseError::kSsidLength);
  TEST_ASSERT_TRUE(wifi::check_credentials("x", "short", c) == ParseError::kPasswordLength);
  TEST_ASSERT_TRUE(wifi::check_credentials("x", std::string(64, 'g').c_str(), c) ==
                   ParseError::kPasswordLength);
  TEST_ASSERT_TRUE(wifi::check_credentials("x", std::string(64, 'a').c_str(), c) ==
                   ParseError::kNone);
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_ssid_and_password);
  RUN_TEST(test_ssid_only_is_open_network);
  RUN_TEST(test_quoted_arguments_with_spaces_and_escapes);
  RUN_TEST(test_backslash_outside_escape_is_kept);
  RUN_TEST(test_errors);
  RUN_TEST(test_length_limits);
  RUN_TEST(test_error_texts);
  RUN_TEST(test_status_line);
  RUN_TEST(test_check_credentials);
  return UNITY_END();
}
