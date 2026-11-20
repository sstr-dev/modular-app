#include <ArduinoJson.h>
#include <unity.h>

#include <cstdio>
#include <cstring>
#include <string>

#include "api_core.h"

using api::Clock;
using api::Reject;
using api::ReplayGuard;

void setUp() {}
void tearDown() {}

static const char kNonce[] = "0123456789abcdef0123456789abcdef";

static void test_parse_key() {
  uint8_t key[api::kKeyBytes] = {};
  std::string hex(64, 'a');
  hex[0] = '0';
  hex[1] = 'F';
  TEST_ASSERT_TRUE(api::parse_key(hex.c_str(), key));
  TEST_ASSERT_EQUAL_HEX8(0x0F, key[0]);
  TEST_ASSERT_EQUAL_HEX8(0xAA, key[31]);
  TEST_ASSERT_FALSE(api::parse_key(hex.substr(0, 62).c_str(), key));
  hex[5] = 'g';
  TEST_ASSERT_FALSE(api::parse_key(hex.c_str(), key));
  TEST_ASSERT_FALSE(api::parse_key(nullptr, key));
}

static void test_from_hex() {
  uint8_t out[4] = {};
  TEST_ASSERT_EQUAL(3, api::from_hex("00aBff", out, sizeof(out)));
  TEST_ASSERT_EQUAL_HEX8(0xAB, out[1]);
  TEST_ASSERT_EQUAL(0, api::from_hex("abc", out, sizeof(out)));
  TEST_ASSERT_EQUAL(0, api::from_hex("0011223344", out, sizeof(out)));
  TEST_ASSERT_EQUAL(0, api::from_hex("zz", out, sizeof(out)));
  TEST_ASSERT_EQUAL(0, api::from_hex(nullptr, out, sizeof(out)));
}

static void test_prefixes_match_the_server() {
  char text[160];
  const size_t length =
      api::request_prefix("POST", "/api/v1/nfc/read", "1700000000", kNonce, text, sizeof(text));
  TEST_ASSERT_EQUAL_STRING("POST\n/api/v1/nfc/read\n1700000000\n0123456789abcdef0123456789abcdef\n",
                           text);
  TEST_ASSERT_EQUAL(std::strlen(text), length);
  TEST_ASSERT_EQUAL(0, api::request_prefix("POST", "/x", "1", kNonce, text, 10));
  TEST_ASSERT_TRUE(api::answer_prefix(409, "abcd1234", text, sizeof(text)) > 0);
  TEST_ASSERT_EQUAL_STRING("409\nabcd1234\n", text);
}

static void test_hex_and_signature_compare() {
  const uint8_t bytes[] = {0x00, 0x9F, 0xE1};
  char hex[7];
  api::to_hex(bytes, sizeof(bytes), hex);
  TEST_ASSERT_EQUAL_STRING("009fe1", hex);
  std::string a(64, 'c');
  std::string b(64, 'C');
  TEST_ASSERT_TRUE(api::same_signature(a.c_str(), b.c_str()));
  b[63] = 'd';
  TEST_ASSERT_FALSE(api::same_signature(a.c_str(), b.c_str()));
  TEST_ASSERT_FALSE(api::same_signature(a.c_str(), a.substr(1).c_str()));
  TEST_ASSERT_FALSE(api::same_signature(a.c_str(), nullptr));
}

static void test_clock() {
  Clock clock;
  uint32_t epoch = 0;
  TEST_ASSERT_FALSE(clock.now(1000, epoch));
  clock.set(1700000000, 5000);
  TEST_ASSERT_TRUE(clock.now(65999, epoch));
  TEST_ASSERT_EQUAL_UINT32(1700000060, epoch);
  // millis() wrap
  clock.set(1700000000, 0xFFFFF000u);
  TEST_ASSERT_TRUE(clock.now(0x00001000u, epoch));
  TEST_ASSERT_EQUAL_UINT32(1700000008, epoch);
}

static void test_replay_guard() {
  Clock clock;
  ReplayGuard guard;
  TEST_ASSERT_TRUE(guard.check("1700000000", kNonce, clock, 0) == Reject::kNoClock);
  clock.set(1700000000, 0);
  TEST_ASSERT_TRUE(guard.check("1700000000", kNonce, clock, 0) == Reject::kNone);
  TEST_ASSERT_TRUE(guard.check("1700000001", kNonce, clock, 0) == Reject::kReplayed);
  TEST_ASSERT_TRUE(guard.check("1700000031", "aaaaaaaa", clock, 0) == Reject::kTooOld);
  TEST_ASSERT_TRUE(guard.check("1699999969", "aaaaaaaa", clock, 0) == Reject::kTooOld);
  TEST_ASSERT_TRUE(guard.check("1700000030", "aaaaaaaa", clock, 0) == Reject::kNone);
  TEST_ASSERT_TRUE(guard.check("17000x0000", "bbbbbbbb", clock, 0) == Reject::kBadTime);
  TEST_ASSERT_TRUE(guard.check("", "bbbbbbbb", clock, 0) == Reject::kBadTime);
  TEST_ASSERT_TRUE(guard.check(nullptr, "bbbbbbbb", clock, 0) == Reject::kBadTime);
  TEST_ASSERT_TRUE(guard.check("1700000000", "short", clock, 0) == Reject::kBadNonce);
  TEST_ASSERT_TRUE(guard.check("1700000000", "zzzzzzzzzz", clock, 0) == Reject::kBadNonce);
  TEST_ASSERT_TRUE(guard.check("1700000000", nullptr, clock, 0) == Reject::kBadNonce);
  TEST_ASSERT_EQUAL_STRING("Request already seen", api::reject_text(Reject::kReplayed));
}

static void test_replay_guard_full_ring() {
  Clock clock;
  clock.set(1700000000, 0);
  ReplayGuard guard;
  char nonce[17];
  // Fill the ring with requests from t-10, then push them out with newer ones.
  for (int i = 0; i < 40; ++i) {
    std::snprintf(nonce, sizeof(nonce), "%016x", i);
    const char* time = i < 32 ? "1699999990" : "1700000000";
    TEST_ASSERT_TRUE(guard.check(time, nonce, clock, 0) == Reject::kNone);
  }
  // Nonce 0 was forgotten, but its time is at the floor: still rejected.
  TEST_ASSERT_TRUE(guard.check("1699999990", "0000000000000000", clock, 0) == Reject::kReplayed);
  TEST_ASSERT_TRUE(guard.check("1700000001", "00000000000000ff", clock, 0) == Reject::kNone);
}

static void test_read_answer() {
  const uint8_t memory[] = {0x04, 0xA1, 0xFE};
  api::TagRead tag;
  tag.uid = "04A1B2C3D4E5F6";
  tag.tag_type = "NTAG215";
  tag.type2 = true;
  tag.memory = memory;
  tag.length = sizeof(memory);
  tag.reader = "PN532";
  char out[512];
  TEST_ASSERT_TRUE(api::build_read_answer(tag, out, sizeof(out)));
  JsonDocument doc;
  TEST_ASSERT_TRUE(deserializeJson(doc, out) == DeserializationError::Ok);
  TEST_ASSERT_EQUAL_STRING("04A1B2C3D4E5F6", doc["uid"]);
  TEST_ASSERT_EQUAL_STRING("NTAG215", doc["tag_type"]);
  TEST_ASSERT_EQUAL_STRING("type2", doc["container"]);
  TEST_ASSERT_EQUAL(4, doc["block_size"].as<int>());
  TEST_ASSERT_EQUAL_STRING("04a1fe", doc["memory"]);
  TEST_ASSERT_FALSE(api::build_read_answer(tag, out, 50));

  api::TagRead classic;
  classic.uid = "D906033A";
  classic.tag_type = "MIFARE Classic";
  classic.reader = "PN532";
  TEST_ASSERT_TRUE(api::build_read_answer(classic, out, sizeof(out)));
  doc.clear();
  TEST_ASSERT_TRUE(deserializeJson(doc, out) == DeserializationError::Ok);
  TEST_ASSERT_TRUE(doc["container"].isNull());
  TEST_ASSERT_EQUAL_STRING("", doc["memory"]);
}

static void test_error() {
  char out[64];
  TEST_ASSERT_TRUE(api::build_error("No tag \"here\"", out, sizeof(out)));
  TEST_ASSERT_EQUAL_STRING("{\"error\":\"No tag \\\"here\\\"\"}", out);
  TEST_ASSERT_FALSE(api::build_error("No tag", out, 8));
}

static void test_ota_request() {
  const char* sha = "ABCDEF0123456789abcdef0123456789abcdef0123456789abcdef0123456789";
  char json[320];
  api::OtaRequest request;
  std::snprintf(json, sizeof(json),
                R"({"path":"/devices/firmware/0b6d/image","size":1234,"sha256":"%s",)"
                R"("version":"station 0.6.0"})",
                sha);
  TEST_ASSERT_TRUE(api::parse_ota_request(json, std::strlen(json), request));
  TEST_ASSERT_EQUAL_STRING("/devices/firmware/0b6d/image", request.path);
  TEST_ASSERT_EQUAL_UINT32(1234, request.size);
  TEST_ASSERT_EQUAL_STRING("abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789",
                           request.sha256);
  TEST_ASSERT_EQUAL_STRING("station 0.6.0", request.version);

  const char* bad_paths[] = {"/devices/firmware/",
                             "/users/me",
                             "/devices/firmware/../../x",
                             "/devices/firmware//x",
                             "/devices/firmware/x?y=1",
                             "/devices/firmware/a b",
                             "http://evil/devices/firmware/x"};
  for (const char* path : bad_paths) {
    api::OtaRequest untouched;
    std::snprintf(json, sizeof(json), R"({"path":"%s","size":1,"sha256":"%s","version":"1"})", path,
                  sha);
    TEST_ASSERT_FALSE_MESSAGE(api::parse_ota_request(json, std::strlen(json), untouched), path);
    TEST_ASSERT_EQUAL_STRING("", untouched.path);
  }
  const char* bad[] = {
      R"({"path":"/devices/firmware/x","size":0,"sha256":"00","version":"1"})",
      R"({"path":"/devices/firmware/x","size":5,"sha256":"00","version":"1"})",
      R"({"path":"/devices/firmware/x","size":-5,"version":"1"})",
      R"({"path":"/devices/firmware/x","sha256":"00"})",
      "[1]",
      "{bad",
  };
  for (const char* body : bad) {
    TEST_ASSERT_FALSE_MESSAGE(api::parse_ota_request(body, std::strlen(body), request), body);
  }
  std::snprintf(json, sizeof(json),
                R"({"path":"/devices/firmware/x","size":1,"sha256":"%.63sg","version":"1"})", sha);
  TEST_ASSERT_FALSE(api::parse_ota_request(json, std::strlen(json), request));
}

static void test_write_request() {
  api::WriteRequest request;
  const char* json = R"({"data":"0300fe00a1b2c3d4","start_block":4,"expect_uid":"04a1b2"})";
  TEST_ASSERT_TRUE(api::parse_write_request(json, std::strlen(json), request));
  TEST_ASSERT_EQUAL(8, request.length);
  TEST_ASSERT_EQUAL(4, request.start_page);
  TEST_ASSERT_EQUAL_HEX8(0xA1, request.data[4]);
  TEST_ASSERT_EQUAL_STRING("04A1B2", request.expect_uid);
  const char* any = R"({"data":"00000000","start_block":4})";
  TEST_ASSERT_TRUE(api::parse_write_request(any, std::strlen(any), request));
  TEST_ASSERT_EQUAL_STRING("", request.expect_uid);

  const char* bad[] = {
      R"({"data":"0300fe","start_block":4})",      // not whole pages
      R"({"data":"0300fe0g","start_block":4})",    // not hex
      R"({"data":"","start_block":4})",            // empty
      R"({"data":"00000000","start_block":-1})",   // page
      R"({"data":"00000000","start_block":256})",  // page
      R"({"data":"00000000","start_block":"4"})",  // type
      R"({"data":"00000000","start_block":4,"expect_uid":"XYZ1"})",
      R"({"data":"00000000","start_block":4,"expect_uid":"123"})",
      R"({"start_block":4})",
      "[]",
  };
  for (const char* body : bad) {
    TEST_ASSERT_FALSE_MESSAGE(api::parse_write_request(body, std::strlen(body), request), body);
  }
  std::string big =
      R"({"data":")" + std::string(2 * api::kMaxWriteBytes + 8, '0') + R"(","start_block":4})";
  TEST_ASSERT_FALSE(api::parse_write_request(big.c_str(), big.size(), request));
}

static void test_write_answer() {
  const uint16_t written[] = {4, 5, 9};
  char out[96];
  TEST_ASSERT_TRUE(api::build_write_answer("04A1B2C3D4E5F6", written, 3, out, sizeof(out)));
  TEST_ASSERT_EQUAL_STRING(R"({"uid":"04A1B2C3D4E5F6","written_blocks":[4,5,9]})", out);
  TEST_ASSERT_TRUE(api::build_write_answer("04", written, 0, out, sizeof(out)));
  TEST_ASSERT_EQUAL_STRING(R"({"uid":"04","written_blocks":[]})", out);
  TEST_ASSERT_FALSE(api::build_write_answer("04A1B2C3D4E5F6", written, 3, out, 10));
}

static void test_percent() {
  TEST_ASSERT_EQUAL_UINT8(0, api::percent(5, 0));
  TEST_ASSERT_EQUAL_UINT8(0, api::percent(0, 100));
  TEST_ASSERT_EQUAL_UINT8(42, api::percent(42, 100));
  TEST_ASSERT_EQUAL_UINT8(99, api::percent(4294967294u, 4294967295u));
  TEST_ASSERT_EQUAL_UINT8(100, api::percent(7, 7));
  TEST_ASSERT_EQUAL_UINT8(100, api::percent(8, 7));
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_parse_key);
  RUN_TEST(test_from_hex);
  RUN_TEST(test_prefixes_match_the_server);
  RUN_TEST(test_hex_and_signature_compare);
  RUN_TEST(test_clock);
  RUN_TEST(test_replay_guard);
  RUN_TEST(test_replay_guard_full_ring);
  RUN_TEST(test_read_answer);
  RUN_TEST(test_error);
  RUN_TEST(test_ota_request);
  RUN_TEST(test_percent);
  RUN_TEST(test_write_request);
  RUN_TEST(test_write_answer);
  return UNITY_END();
}
