#include <unity.h>

#include "scale_core.h"

void setUp() {}
void tearDown() {}

static void test_median_odd_ignores_spike() {
  const int32_t values[] = {100, 5000000, 101, 99, 102};
  TEST_ASSERT_EQUAL_INT32(101, scale::median(values, 5));
}

static void test_median_even_averages_middle() {
  const int32_t values[] = {10, 40, 20, 30};
  TEST_ASSERT_EQUAL_INT32(25, scale::median(values, 4));
}

static void test_median_empty_is_zero() { TEST_ASSERT_EQUAL_INT32(0, scale::median(nullptr, 0)); }

static void test_median_does_not_overflow() {
  const int32_t values[] = {2147483600, 2147483646};
  TEST_ASSERT_EQUAL_INT32(2147483623, scale::median(values, 2));
}

static void test_to_grams_uses_offset_and_factor() {
  scale::Calibration cal;
  cal.offset = 8000;
  cal.factor = 420.0f;
  TEST_ASSERT_FLOAT_WITHIN(0.01f, 1000.0f, scale::to_grams(8000 + 420000, cal));
  TEST_ASSERT_FLOAT_WITHIN(0.01f, 0.0f, scale::to_grams(8000, cal));
}

static void test_calibrate_with_known_weight() {
  scale::Calibration cal;
  cal.offset = -1200;
  TEST_ASSERT_TRUE(scale::calibrate(cal, -1200 + 210000, 500.0f));
  TEST_ASSERT_FLOAT_WITHIN(0.01f, 420.0f, cal.factor);
  TEST_ASSERT_FLOAT_WITHIN(0.01f, 500.0f, scale::to_grams(-1200 + 210000, cal));
}

static void test_calibrate_rejects_invalid_input() {
  scale::Calibration cal;
  cal.offset = 100;
  cal.factor = 7.0f;
  TEST_ASSERT_FALSE(scale::calibrate(cal, 100, 500.0f));  // nothing on the scale
  TEST_ASSERT_FALSE(scale::calibrate(cal, 5000, 0.0f));   // no known weight
  TEST_ASSERT_FALSE(scale::calibrate(cal, 5000, -10.0f));
  TEST_ASSERT_FLOAT_WITHIN(0.001f, 7.0f, cal.factor);  // unchanged
}

static void test_remaining_grams() {
  TEST_ASSERT_FLOAT_WITHIN(0.01f, 750.0f, scale::remaining_grams(1000.0f, 250.0f));
  TEST_ASSERT_FLOAT_WITHIN(0.01f, 0.0f, scale::remaining_grams(200.0f, 250.0f));
}

static void test_format_grams() {
  char text[16];
  TEST_ASSERT_TRUE(scale::format_grams(1234.56f, true, text, sizeof(text)));
  TEST_ASSERT_EQUAL_STRING("1234.6 g", text);
  TEST_ASSERT_TRUE(scale::format_grams(-0.04f, true, text, sizeof(text)));
  TEST_ASSERT_EQUAL_STRING("0.0 g", text);
  TEST_ASSERT_TRUE(scale::format_grams(-12.3f, true, text, sizeof(text)));
  TEST_ASSERT_EQUAL_STRING("-12.3 g", text);
  TEST_ASSERT_TRUE(scale::format_grams(500.0f, false, text, sizeof(text)));
  TEST_ASSERT_EQUAL_STRING("-- g", text);
}

static void test_format_grams_small_buffer() {
  char text[6] = "x";
  TEST_ASSERT_FALSE(scale::format_grams(1234.5f, true, text, sizeof(text)));
  TEST_ASSERT_EQUAL_STRING("", text);
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_median_odd_ignores_spike);
  RUN_TEST(test_median_even_averages_middle);
  RUN_TEST(test_median_empty_is_zero);
  RUN_TEST(test_median_does_not_overflow);
  RUN_TEST(test_to_grams_uses_offset_and_factor);
  RUN_TEST(test_calibrate_with_known_weight);
  RUN_TEST(test_calibrate_rejects_invalid_input);
  RUN_TEST(test_remaining_grams);
  RUN_TEST(test_format_grams);
  RUN_TEST(test_format_grams_small_buffer);
  return UNITY_END();
}
