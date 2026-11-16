#include <unity.h>

#include <initializer_list>

#include "nfc_core.h"

using nfc::TagPresence;

void setUp() {}
void tearDown() {}

static nfc::Uid make_uid(std::initializer_list<uint8_t> bytes) {
  nfc::Uid uid;
  for (uint8_t b : bytes) {
    uid.bytes[uid.length++] = b;
  }
  return uid;
}

static void test_format_uid_upper_hex_without_separators() {
  char text[nfc::kUidTextSize];
  TEST_ASSERT_TRUE(
      nfc::format_uid(make_uid({0x04, 0xa1, 0x0b, 0xff, 0x00, 0x5c, 0x80}), text, sizeof(text)));
  TEST_ASSERT_EQUAL_STRING("04A10BFF005C80", text);
}

static void test_format_uid_rejects_empty_and_small_buffer() {
  char text[nfc::kUidTextSize] = "x";
  TEST_ASSERT_FALSE(nfc::format_uid(nfc::Uid{}, text, sizeof(text)));
  TEST_ASSERT_EQUAL_STRING("", text);

  char small[8] = "x";  // 4-byte UID needs 9 chars
  TEST_ASSERT_FALSE(nfc::format_uid(make_uid({1, 2, 3, 4}), small, sizeof(small)));
  TEST_ASSERT_EQUAL_STRING("", small);
}

static void test_presence_reports_arrival_once() {
  TagPresence presence;
  const nfc::Uid tag = make_uid({1, 2, 3, 4});
  TEST_ASSERT_TRUE(presence.update(true, tag) == TagPresence::Event::kArrived);
  TEST_ASSERT_TRUE(presence.update(true, tag) == TagPresence::Event::kNone);
  TEST_ASSERT_TRUE(presence.present());
}

static void test_presence_tolerates_single_missed_reads() {
  TagPresence presence(3);
  const nfc::Uid tag = make_uid({1, 2, 3, 4});
  presence.update(true, tag);
  TEST_ASSERT_TRUE(presence.update(false, tag) == TagPresence::Event::kNone);
  TEST_ASSERT_TRUE(presence.update(false, tag) == TagPresence::Event::kNone);
  TEST_ASSERT_TRUE(presence.update(true, tag) == TagPresence::Event::kNone);  // back, no event
  TEST_ASSERT_TRUE(presence.present());
}

static void test_presence_reports_removal_after_misses() {
  TagPresence presence(3);
  const nfc::Uid tag = make_uid({1, 2, 3, 4});
  presence.update(true, tag);
  presence.update(false, tag);
  presence.update(false, tag);
  TEST_ASSERT_TRUE(presence.update(false, tag) == TagPresence::Event::kRemoved);
  TEST_ASSERT_FALSE(presence.present());
  TEST_ASSERT_TRUE(presence.update(false, tag) == TagPresence::Event::kNone);
  TEST_ASSERT_TRUE(presence.update(true, tag) == TagPresence::Event::kArrived);  // put back
}

static void test_presence_reports_swapped_tag() {
  TagPresence presence;
  presence.update(true, make_uid({1, 2, 3, 4}));
  const nfc::Uid other = make_uid({0x04, 5, 6, 7, 8, 9, 10});
  TEST_ASSERT_TRUE(presence.update(true, other) == TagPresence::Event::kArrived);
  TEST_ASSERT_TRUE(nfc::same_uid(presence.current(), other));
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_format_uid_upper_hex_without_separators);
  RUN_TEST(test_format_uid_rejects_empty_and_small_buffer);
  RUN_TEST(test_presence_reports_arrival_once);
  RUN_TEST(test_presence_tolerates_single_missed_reads);
  RUN_TEST(test_presence_reports_removal_after_misses);
  RUN_TEST(test_presence_reports_swapped_tag);
  return UNITY_END();
}
