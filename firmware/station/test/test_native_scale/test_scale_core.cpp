#include <unity.h>

#include <cstring>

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

static void test_check_samples_ok_with_noise() {
  const int32_t values[] = {84213, 84230, 84198, 84221, 84207};
  TEST_ASSERT_EQUAL(scale::Status::kOk, scale::check_samples(values, 5));
}

static void test_check_samples_stuck_low() {
  const int32_t zeros[] = {0, 0, 0, 0, 0};
  TEST_ASSERT_EQUAL(scale::Status::kStuck, scale::check_samples(zeros, 5));
  const int32_t ones[] = {-1, -1, 0, -1, 12};
  TEST_ASSERT_EQUAL(scale::Status::kStuck, scale::check_samples(ones, 5));
}

static void test_check_samples_single_zero_is_ok() {
  const int32_t values[] = {3, 0, -2, 1, 0};  // tared cell near zero: noise, two exact zeros
  TEST_ASSERT_EQUAL(scale::Status::kOk, scale::check_samples(values, 5));
}

static void test_check_samples_saturated() {
  const int32_t high[] = {scale::kRawMax, scale::kRawMax, scale::kRawMax, 8000000, scale::kRawMax};
  TEST_ASSERT_EQUAL(scale::Status::kSaturated, scale::check_samples(high, 5));
  const int32_t low[] = {scale::kRawMin, scale::kRawMin, scale::kRawMin, 1, 2};
  TEST_ASSERT_EQUAL(scale::Status::kSaturated, scale::check_samples(low, 5));
}

static void test_check_samples_empty_is_not_ready() {
  TEST_ASSERT_EQUAL(scale::Status::kNotReady, scale::check_samples(nullptr, 0));
}

static void test_status_text_fits_display() {
  const scale::Status all[] = {scale::Status::kOk, scale::Status::kNotReady, scale::Status::kStuck,
                               scale::Status::kSaturated};
  for (const auto status : all) {
    TEST_ASSERT_TRUE(std::strlen(scale::status_text(status)) <= 31);
  }
}

static scale::Calibration calibrated() {
  scale::Calibration cal;
  cal.offset = 10000;
  cal.factor = 100.0f;  // 100 raw units per gram
  return cal;
}

// Feeds `count` readings of `grams`; returns true if one of them triggered.
static bool feed(scale::AutoTare& tare, const scale::Calibration& cal, float grams, int count,
                 int32_t& offset) {
  bool fired = false;
  for (int i = 0; i < count; ++i) {
    const auto raw = static_cast<int32_t>(cal.offset + grams * cal.factor);
    fired = tare.update(raw, cal, offset) || fired;
  }
  return fired;
}

static void test_auto_tare_corrects_drift_after_run() {
  const scale::Calibration cal = calibrated();
  scale::AutoTare tare;
  int32_t offset = 0;
  TEST_ASSERT_FALSE(feed(tare, cal, 3.0f, 9, offset));
  TEST_ASSERT_TRUE(feed(tare, cal, 3.0f, 1, offset));
  TEST_ASSERT_EQUAL_INT32(10300, offset);
}

static void test_auto_tare_corrects_negative_drift() {
  const scale::Calibration cal = calibrated();
  scale::AutoTare tare;
  int32_t offset = 0;
  TEST_ASSERT_TRUE(feed(tare, cal, -4.0f, 10, offset));
  TEST_ASSERT_EQUAL_INT32(9600, offset);
}

static void test_auto_tare_ignores_spool() {
  const scale::Calibration cal = calibrated();
  scale::AutoTare tare;
  int32_t offset = 0;
  TEST_ASSERT_FALSE(feed(tare, cal, 250.0f, 30, offset));  // empty spool on the scale
  TEST_ASSERT_FALSE(feed(tare, cal, 10.5f, 30, offset));   // just outside the window
}

static void test_auto_tare_leaves_small_deviation() {
  const scale::Calibration cal = calibrated();
  scale::AutoTare tare;
  int32_t offset = 0;
  TEST_ASSERT_FALSE(feed(tare, cal, 0.3f, 30, offset));
}

static void test_auto_tare_needs_steady_readings() {
  const scale::Calibration cal = calibrated();
  scale::AutoTare tare;
  int32_t offset = 0;
  // Alternating 1 g / 6 g (spread 5 g > 2 g): never a steady run.
  for (int i = 0; i < 30; ++i) {
    TEST_ASSERT_FALSE(feed(tare, cal, (i % 2 == 0) ? 1.0f : 6.0f, 1, offset));
  }
}

static void test_auto_tare_restarts_after_load() {
  const scale::Calibration cal = calibrated();
  scale::AutoTare tare;
  int32_t offset = 0;
  TEST_ASSERT_FALSE(feed(tare, cal, 3.0f, 9, offset));
  TEST_ASSERT_FALSE(feed(tare, cal, 800.0f, 1, offset));  // spool put on, run is lost
  TEST_ASSERT_FALSE(feed(tare, cal, 3.0f, 9, offset));
  TEST_ASSERT_TRUE(feed(tare, cal, 3.0f, 1, offset));
}

static void test_auto_tare_off_without_calibration() {
  scale::Calibration cal;  // factor 1: never calibrated
  cal.offset = 10000;
  scale::AutoTare tare;
  int32_t offset = 0;
  TEST_ASSERT_FALSE(scale::is_calibrated(cal));
  TEST_ASSERT_FALSE(feed(tare, cal, 3.0f, 30, offset));
}

using Event = scale::StableWeight::Event;

// Feeds the readings; returns the last event other than kNone.
static Event feed_weights(scale::StableWeight& scale_state, const float* grams, size_t count) {
  Event last = Event::kNone;
  for (size_t i = 0; i < count; ++i) {
    const Event event = scale_state.update(grams[i]);
    if (event != Event::kNone) {
      last = event;
    }
  }
  return last;
}

static void test_stable_settles_once_per_spool() {
  scale::StableWeight scale_state;
  const float placing[] = {0.0f, 640.0f, 1180.0f, 1251.0f, 1250.2f, 1250.6f};
  TEST_ASSERT_EQUAL(Event::kNone, feed_weights(scale_state, placing, 6));
  TEST_ASSERT_EQUAL(Event::kSettled, scale_state.update(1250.4f));  // 4th steady reading
  TEST_ASSERT_FLOAT_WITHIN(0.1f, 1250.55f, scale_state.settled_weight());
  TEST_ASSERT_TRUE(scale_state.settled());
  const float resting[] = {1250.4f, 1250.9f, 1250.1f, 1250.7f, 1250.3f, 1250.5f};
  TEST_ASSERT_EQUAL(Event::kNone, feed_weights(scale_state, resting, 6));  // no repeats
}

static void test_stable_needs_steady_window() {
  scale::StableWeight scale_state;
  const float wobbling[] = {800.0f, 803.0f, 799.0f, 804.0f, 800.0f, 802.5f, 798.0f};
  TEST_ASSERT_EQUAL(Event::kNone, feed_weights(scale_state, wobbling, 7));
  TEST_ASSERT_FALSE(scale_state.stable());
  TEST_ASSERT_FALSE(scale_state.settled());
}

static void test_stable_clears_when_lifted() {
  scale::StableWeight scale_state;
  const float spool[] = {500.0f, 500.2f, 499.9f, 500.1f};
  TEST_ASSERT_EQUAL(Event::kSettled, feed_weights(scale_state, spool, 4));
  TEST_ASSERT_EQUAL(Event::kCleared, scale_state.update(2.0f));
  TEST_ASSERT_FALSE(scale_state.settled());
  TEST_ASSERT_EQUAL(Event::kNone, scale_state.update(0.0f));
}

static void test_stable_settles_again_after_change() {
  scale::StableWeight scale_state;
  const float first[] = {500.0f, 500.0f, 500.0f, 500.0f};
  TEST_ASSERT_EQUAL(Event::kSettled, feed_weights(scale_state, first, 4));
  const float small_change[] = {501.5f, 501.5f, 501.5f, 501.5f};  // < 3 g: same spool
  TEST_ASSERT_EQUAL(Event::kNone, feed_weights(scale_state, small_change, 4));
  const float swapped[] = {900.0f, 900.0f, 900.0f, 900.0f};  // spool swapped without lifting
  TEST_ASSERT_EQUAL(Event::kSettled, feed_weights(scale_state, swapped, 4));
  TEST_ASSERT_FLOAT_WITHIN(0.01f, 900.0f, scale_state.settled_weight());
}

static void test_stable_ignores_empty_scale() {
  scale::StableWeight scale_state;
  const float empty[] = {0.2f, -0.1f, 0.0f, 0.3f, 0.1f, 0.0f, 5.0f, 5.0f, 5.0f, 5.0f};
  TEST_ASSERT_EQUAL(Event::kNone, feed_weights(scale_state, empty, 10));
  TEST_ASSERT_TRUE(scale_state.stable());  // steady, but nothing on it
  TEST_ASSERT_FALSE(scale_state.settled());
}

static void test_stable_reset_forgets_readings() {
  scale::StableWeight scale_state;
  const float spool[] = {500.0f, 500.0f, 500.0f, 500.0f};
  TEST_ASSERT_EQUAL(Event::kSettled, feed_weights(scale_state, spool, 4));
  scale_state.reset();
  TEST_ASSERT_FALSE(scale_state.settled());
  TEST_ASSERT_FALSE(scale_state.stable());
  const float again[] = {500.0f, 500.0f, 500.0f};
  TEST_ASSERT_EQUAL(Event::kNone, feed_weights(scale_state, again, 3));
  TEST_ASSERT_EQUAL(Event::kSettled, scale_state.update(500.0f));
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
  RUN_TEST(test_check_samples_ok_with_noise);
  RUN_TEST(test_check_samples_stuck_low);
  RUN_TEST(test_check_samples_single_zero_is_ok);
  RUN_TEST(test_check_samples_saturated);
  RUN_TEST(test_check_samples_empty_is_not_ready);
  RUN_TEST(test_status_text_fits_display);
  RUN_TEST(test_auto_tare_corrects_drift_after_run);
  RUN_TEST(test_auto_tare_corrects_negative_drift);
  RUN_TEST(test_auto_tare_ignores_spool);
  RUN_TEST(test_auto_tare_leaves_small_deviation);
  RUN_TEST(test_auto_tare_needs_steady_readings);
  RUN_TEST(test_auto_tare_restarts_after_load);
  RUN_TEST(test_auto_tare_off_without_calibration);
  RUN_TEST(test_stable_settles_once_per_spool);
  RUN_TEST(test_stable_needs_steady_window);
  RUN_TEST(test_stable_clears_when_lifted);
  RUN_TEST(test_stable_settles_again_after_change);
  RUN_TEST(test_stable_ignores_empty_scale);
  RUN_TEST(test_stable_reset_forgets_readings);
  return UNITY_END();
}
