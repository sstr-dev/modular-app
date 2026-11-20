#include <unity.h>

#include <cstdint>
#include <cstring>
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

static void test_type2_read_length() {
  uint8_t memory[64] = {};
  memory[12] = 0xE1;
  // Empty NDEF message: 03 00 FE
  memory[16] = 0x03;
  memory[17] = 0x00;
  memory[18] = 0xFE;
  TEST_ASSERT_EQUAL(19, nfc::type2_read_length(memory, 32, 512));
  // Lock control TLV before the NDEF TLV, 3-byte length form.
  uint8_t big[48] = {};
  big[16] = 0x00;  // NULL
  big[17] = 0x01;  // lock control, 3 bytes
  big[18] = 0x03;
  big[22] = 0x03;  // NDEF
  big[23] = 0xFF;
  big[24] = 0x01;
  big[25] = 0x00;  // 256 bytes
  TEST_ASSERT_EQUAL(16 + 6 + 4 + 256 + 1, nfc::type2_read_length(big, 32, 924));
  TEST_ASSERT_EQUAL(100, nfc::type2_read_length(big, 32, 100));  // capped
  TEST_ASSERT_EQUAL(0, nfc::type2_read_length(big, 24, 924));    // length not read yet
  uint8_t terminator[32] = {};
  terminator[16] = 0xFE;
  TEST_ASSERT_EQUAL(17, nfc::type2_read_length(terminator, 32, 924));
  uint8_t zeros[32] = {};
  TEST_ASSERT_EQUAL(0, nfc::type2_read_length(zeros, 32, 924));
  TEST_ASSERT_EQUAL(32, nfc::type2_read_length(zeros, 32, 32));
}

// Simulated Type 2 tag for read_type2(): answers page reads from `memory`
// and can fail at one page.
struct FakeTag {
  uint8_t memory[nfc::kMaxTagBytes] = {};
  size_t fail_at = SIZE_MAX;
  size_t reads = 0;
};

static bool read_fake(size_t first, size_t count, uint8_t* out, void* context) {
  auto* tag = static_cast<FakeTag*>(context);
  ++tag->reads;
  if (first <= tag->fail_at && tag->fail_at < first + count) {
    return false;
  }
  std::memcpy(out, tag->memory + first * nfc::kPageBytes, count * nfc::kPageBytes);
  return true;
}

static void test_read_type2_stops_after_the_ndef_message() {
  FakeTag tag;
  tag.memory[12] = 0xE1;  // capability container
  tag.memory[14] = 0x6D;  // NTAG216 data area
  tag.memory[16] = 0x03;  // NDEF TLV, 20 bytes
  tag.memory[17] = 20;
  for (size_t i = 0; i < 20; ++i) {
    tag.memory[18 + i] = static_cast<uint8_t>(i + 1);
  }
  tag.memory[38] = 0xFE;
  nfc::TagMemory out;
  size_t failed = 0;
  TEST_ASSERT_TRUE(nfc::read_type2(read_fake, &tag, out, failed));
  TEST_ASSERT_EQUAL_STRING("NTAG216", out.tag_type);
  // Needs bytes up to 39 (terminator): pages 0-3, 4-7, 8-11 -> 48 bytes, 3 reads.
  TEST_ASSERT_EQUAL(48, out.length);
  TEST_ASSERT_EQUAL(3, tag.reads);
  TEST_ASSERT_EQUAL_MEMORY(tag.memory, out.bytes, 48);
}

static void test_read_type2_unformatted_and_failures() {
  FakeTag blank;
  nfc::TagMemory out;
  size_t failed = 99;
  TEST_ASSERT_TRUE(nfc::read_type2(read_fake, &blank, out, failed));
  TEST_ASSERT_EQUAL_STRING("NTAG / Ultralight", out.tag_type);
  TEST_ASSERT_EQUAL(16, out.length);

  FakeTag broken;
  broken.memory[12] = 0xE1;
  broken.memory[14] = 0x12;  // NTAG213
  broken.fail_at = 5;
  nfc::TagMemory partial;
  TEST_ASSERT_FALSE(nfc::read_type2(read_fake, &broken, partial, failed));
  TEST_ASSERT_EQUAL(4, failed);  // the chunk starting at page 4
  broken.fail_at = 0;
  TEST_ASSERT_FALSE(nfc::read_type2(read_fake, &broken, partial, failed));
  TEST_ASSERT_EQUAL(0, failed);
}

// Writable simulated tag: pages in `memory`; `locked` pages ignore writes.
struct WritableTag {
  FakeTag tag;
  size_t locked = SIZE_MAX;
  size_t fail_write_at = SIZE_MAX;
  size_t writes = 0;
};

static bool read_writable(size_t first, size_t count, uint8_t* out, void* context) {
  return read_fake(first, count, out, &static_cast<WritableTag*>(context)->tag);
}

static bool write_writable(size_t page, const uint8_t* data, void* context) {
  auto* tag = static_cast<WritableTag*>(context);
  ++tag->writes;
  if (page == tag->fail_write_at) {
    return false;
  }
  if (page != tag->locked) {
    std::memcpy(tag->tag.memory + page * nfc::kPageBytes, data, nfc::kPageBytes);
  }
  return true;
}

static WritableTag ntag213() {
  WritableTag tag;
  tag.tag.memory[12] = 0xE1;
  tag.tag.memory[14] = 0x12;  // 144-byte data area: pages 4-39
  tag.tag.memory[16] = 0x03;  // empty NDEF message
  tag.tag.memory[18] = 0xFE;
  return tag;
}

static void test_write_type2_only_changed_pages() {
  WritableTag tag = ntag213();
  uint8_t data[12] = {0x03, 0x00, 0xFE, 0x00, 1, 2, 3, 4, 5, 6, 7, 8};  // page 4 unchanged
  uint16_t written[8];
  size_t count = 0;
  size_t failed = 0;
  TEST_ASSERT_TRUE(nfc::write_type2(read_writable, write_writable, &tag, tag.tag.memory, data,
                                    sizeof(data), 4, written, 8, count,
                                    failed) == nfc::WriteResult::kOk);
  TEST_ASSERT_EQUAL(2, count);
  TEST_ASSERT_EQUAL(5, written[0]);
  TEST_ASSERT_EQUAL(6, written[1]);
  TEST_ASSERT_EQUAL(2, tag.writes);
  TEST_ASSERT_EQUAL_MEMORY(data, tag.tag.memory + 16, sizeof(data));
  // The same data again changes nothing.
  TEST_ASSERT_TRUE(nfc::write_type2(read_writable, write_writable, &tag, tag.tag.memory, data,
                                    sizeof(data), 4, written, 8, count,
                                    failed) == nfc::WriteResult::kOk);
  TEST_ASSERT_EQUAL(0, count);
}

static void test_write_type2_refuses_outside_the_data_area() {
  WritableTag tag = ntag213();
  uint8_t page[4] = {9, 9, 9, 9};
  uint16_t written[4];
  size_t count = 0;
  size_t failed = 0;
  // CC (page 3), beyond the data area (page 40) and partial pages.
  TEST_ASSERT_TRUE(nfc::write_type2(read_writable, write_writable, &tag, tag.tag.memory, page, 4, 3,
                                    written, 4, count, failed) == nfc::WriteResult::kOutOfRange);
  TEST_ASSERT_TRUE(nfc::write_type2(read_writable, write_writable, &tag, tag.tag.memory, page, 4,
                                    40, written, 4, count,
                                    failed) == nfc::WriteResult::kOutOfRange);
  TEST_ASSERT_TRUE(nfc::write_type2(read_writable, write_writable, &tag, tag.tag.memory, page, 3, 4,
                                    written, 4, count, failed) == nfc::WriteResult::kOutOfRange);
  TEST_ASSERT_TRUE(nfc::write_type2(read_writable, write_writable, &tag, tag.tag.memory, page, 4,
                                    39, written, 4, count, failed) == nfc::WriteResult::kOk);
  TEST_ASSERT_EQUAL(0, tag.writes - 1);  // only the last valid one wrote

  WritableTag blank;
  TEST_ASSERT_TRUE(nfc::write_type2(read_writable, write_writable, &blank, blank.tag.memory, page,
                                    4, 4, written, 4, count,
                                    failed) == nfc::WriteResult::kNotFormatted);
}

static void test_write_type2_failures() {
  uint8_t data[8] = {1, 1, 1, 1, 2, 2, 2, 2};
  uint16_t written[4];
  size_t count = 0;
  size_t failed = 0;
  WritableTag locked = ntag213();
  locked.locked = 5;
  TEST_ASSERT_TRUE(nfc::write_type2(read_writable, write_writable, &locked, locked.tag.memory, data,
                                    sizeof(data), 4, written, 4, count,
                                    failed) == nfc::WriteResult::kVerifyFailed);
  TEST_ASSERT_EQUAL(5, failed);
  TEST_ASSERT_EQUAL(1, count);  // page 4 was written before

  WritableTag refusing = ntag213();
  refusing.fail_write_at = 4;
  TEST_ASSERT_TRUE(nfc::write_type2(read_writable, write_writable, &refusing, refusing.tag.memory,
                                    data, sizeof(data), 4, written, 4, count,
                                    failed) == nfc::WriteResult::kWriteFailed);
  TEST_ASSERT_EQUAL(4, failed);

  WritableTag unreadable = ntag213();
  unreadable.tag.fail_at = 4;
  TEST_ASSERT_TRUE(nfc::write_type2(read_writable, write_writable, &unreadable,
                                    unreadable.tag.memory, data, sizeof(data), 4, written, 4, count,
                                    failed) == nfc::WriteResult::kReadFailed);
  TEST_ASSERT_EQUAL_STRING("The tag did not keep the data (locked?)",
                           nfc::write_result_text(nfc::WriteResult::kVerifyFailed));
}

static void test_ntag_names() {
  TEST_ASSERT_EQUAL_STRING("NTAG213", nfc::ntag_name(0x12));
  TEST_ASSERT_EQUAL_STRING("NTAG215", nfc::ntag_name(0x3E));
  TEST_ASSERT_EQUAL_STRING("NTAG / Ultralight", nfc::ntag_name(0x06));
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_format_uid_upper_hex_without_separators);
  RUN_TEST(test_format_uid_rejects_empty_and_small_buffer);
  RUN_TEST(test_presence_reports_arrival_once);
  RUN_TEST(test_presence_tolerates_single_missed_reads);
  RUN_TEST(test_presence_reports_removal_after_misses);
  RUN_TEST(test_presence_reports_swapped_tag);
  RUN_TEST(test_type2_read_length);
  RUN_TEST(test_read_type2_stops_after_the_ndef_message);
  RUN_TEST(test_read_type2_unformatted_and_failures);
  RUN_TEST(test_ntag_names);
  RUN_TEST(test_write_type2_only_changed_pages);
  RUN_TEST(test_write_type2_refuses_outside_the_data_area);
  RUN_TEST(test_write_type2_failures);
  return UNITY_END();
}
