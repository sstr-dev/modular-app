#include <unity.h>

#include "screen_core.h"

void setUp() {}
void tearDown() {}

using screen::Level;

static void test_on_dim_off() {
  screen::IdleTimer timer(60);
  timer.activity(1000);
  TEST_ASSERT_EQUAL(Level::kOn, timer.level(1000));
  TEST_ASSERT_EQUAL(Level::kOn, timer.level(30999));
  TEST_ASSERT_EQUAL(Level::kDim, timer.level(31000));
  TEST_ASSERT_EQUAL(Level::kDim, timer.level(60999));
  TEST_ASSERT_EQUAL(Level::kOff, timer.level(61000));
}

static void test_activity_wakes() {
  screen::IdleTimer timer(60);
  timer.activity(0);
  TEST_ASSERT_EQUAL(Level::kOff, timer.level(90000));
  timer.activity(90000);
  TEST_ASSERT_EQUAL(Level::kOn, timer.level(90001));
}

static void test_zero_keeps_on() {
  screen::IdleTimer timer(0);
  TEST_ASSERT_EQUAL(Level::kOn, timer.level(10UL * 3600UL * 1000UL));
}

static void test_timeout_is_clamped() {
  screen::IdleTimer timer;
  timer.set_timeout(60000);
  TEST_ASSERT_EQUAL_UINT16(screen::kMaxTimeoutS, timer.timeout_s());
}

static void test_survives_millis_wrap() {
  screen::IdleTimer timer(60);
  const uint32_t before_wrap = 0xFFFFFFFFU - 5000U;
  timer.activity(before_wrap);
  TEST_ASSERT_EQUAL(Level::kOn, timer.level(before_wrap + 10000U));  // wrapped
  TEST_ASSERT_EQUAL(Level::kOff, timer.level(before_wrap + 61000U));
}

static void test_weight_change_wakes() {
  screen::IdleTimer timer(60);
  timer.activity(0);
  TEST_ASSERT_FALSE(timer.weight(0.0f, 0));      // first reading: reference only
  TEST_ASSERT_FALSE(timer.weight(3.0f, 70000));  // drift / noise
  TEST_ASSERT_EQUAL(Level::kOff, timer.level(70000));
  TEST_ASSERT_TRUE(timer.weight(250.0f, 71000));  // spool placed
  TEST_ASSERT_EQUAL(Level::kOn, timer.level(71000));
  TEST_ASSERT_FALSE(timer.weight(252.0f, 72000));  // resting spool
  TEST_ASSERT_TRUE(timer.weight(0.0f, 140000));    // lifted off
  TEST_ASSERT_EQUAL(Level::kOn, timer.level(140000));
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_on_dim_off);
  RUN_TEST(test_activity_wakes);
  RUN_TEST(test_zero_keeps_on);
  RUN_TEST(test_timeout_is_clamped);
  RUN_TEST(test_survives_millis_wrap);
  RUN_TEST(test_weight_change_wakes);
  return UNITY_END();
}
