// ST7789 SPI display (1.69", 240 x 280, portrait) on its own SPI bus, so
// display refreshes do not interfere with the NFC reader.
#include "display.h"

#if defined(STATION_DISPLAY_ST7789)

#include <Adafruit_GFX.h>
#include <Adafruit_ST7789.h>
#include <Arduino.h>
#include <SPI.h>

#include <cstring>

#include "scale_core.h"

namespace display {
namespace {

constexpr uint32_t kSpiHz = 40000000;
constexpr int16_t kMargin = 12;  // keeps text off the rounded panel corners

// RGB565 colours.
constexpr uint16_t kBackground = 0x0000;
constexpr uint16_t kHeader = 0x10A6;  // dark blue
constexpr uint16_t kText = 0xFFFF;
constexpr uint16_t kMuted = 0x8410;  // grey
constexpr uint16_t kOk = 0x07E0;     // green
constexpr uint16_t kWarn = 0xFD20;   // orange

// Layout (y positions in pixels).
constexpr int16_t kHeaderHeight = 36;
constexpr int16_t kWeightLabelY = 52;
constexpr int16_t kWeightY = 72;
constexpr int16_t kWeightHeight = 32;  // text size 4 = 32 px
constexpr int16_t kRawY = 112;
constexpr int16_t kNfcLabelY = 152;
constexpr int16_t kReaderY = 172;
constexpr int16_t kTagY = 196;

SPIClass display_spi(HSPI);
Adafruit_ST7789 tft(&display_spi, TFT_CS_PIN, TFT_DC_PIN, TFT_RST_PIN);
// Off-screen buffer for the large weight value: drawn in one go, no flicker.
GFXcanvas16 weight_canvas(TFT_WIDTH - 2 * kMargin, kWeightHeight);

bool ready = false;
bool drawn = false;  // first update draws everything
State shown;
char shown_weight[16] = "";
char shown_reader[24] = "";
char shown_uid[24] = "";

void draw_label(int16_t y, const char* text) {
  tft.setTextSize(1);
  tft.setTextColor(kMuted, kBackground);
  tft.setCursor(kMargin, y);
  tft.print(text);
}

// Clears one text line and prints `text` in it.
void draw_line(int16_t y, uint8_t size, uint16_t color, const char* text) {
  tft.fillRect(kMargin, y, TFT_WIDTH - 2 * kMargin, 8 * size, kBackground);
  tft.setTextSize(size);
  tft.setTextColor(color, kBackground);
  tft.setCursor(kMargin, y);
  tft.print(text);
}

void draw_static() {
  tft.fillScreen(kBackground);
  tft.fillRect(0, 0, TFT_WIDTH, kHeaderHeight, kHeader);
  tft.setTextSize(2);
  tft.setTextColor(kText, kHeader);
  tft.setCursor(kMargin + 20, 11);  // header text clear of the rounded corners
  tft.print("Spool station");
  draw_label(kWeightLabelY, "WEIGHT");
  draw_label(kNfcLabelY, "NFC");
}

void draw_weight(const State& state) {
  char text[16];
  scale::format_grams(state.grams, state.scale_ok, text, sizeof(text));
  if (drawn && std::strcmp(text, shown_weight) == 0) {
    return;
  }
  std::strncpy(shown_weight, text, sizeof(shown_weight) - 1);
  weight_canvas.fillScreen(kBackground);
  weight_canvas.setTextSize(4);
  weight_canvas.setTextColor(state.scale_ok ? kText : kMuted);
  weight_canvas.setCursor(0, 0);
  weight_canvas.print(text);
  tft.drawRGBBitmap(kMargin, kWeightY, weight_canvas.getBuffer(), weight_canvas.width(),
                    weight_canvas.height());
}

void draw_raw(const State& state) {
  if (drawn && state.scale_ok == shown.scale_ok && state.raw == shown.raw) {
    return;
  }
  char text[32];
  if (state.scale_ok) {
    snprintf(text, sizeof(text), "raw %ld", static_cast<long>(state.raw));
    draw_line(kRawY, 1, kMuted, text);
  } else {
    draw_line(kRawY, 1, kWarn, "HX711 not ready");
  }
}

void draw_nfc(const State& state) {
  if (!drawn || state.nfc_ready != shown.nfc_ready ||
      std::strcmp(state.nfc_reader, shown_reader) != 0) {
    std::strncpy(shown_reader, state.nfc_reader, sizeof(shown_reader) - 1);
    char text[40];
    snprintf(text, sizeof(text), "%s%s", state.nfc_reader, state.nfc_ready ? "" : " - off");
    draw_line(kReaderY, 1, state.nfc_ready ? kMuted : kWarn, text);
  }
  const char* uid = state.tag_present ? state.tag_uid : "";
  if (drawn && state.tag_present == shown.tag_present && std::strcmp(uid, shown_uid) == 0) {
    return;
  }
  std::strncpy(shown_uid, uid, sizeof(shown_uid) - 1);
  if (!state.nfc_ready) {
    draw_line(kTagY, 2, kMuted, "");
  } else if (!state.tag_present) {
    draw_line(kTagY, 2, kMuted, "no tag");
  } else {
    // Size 2 fits 18 characters (7-byte UID); longer UIDs use size 1.
    draw_line(kTagY, std::strlen(uid) <= 18 ? 2 : 1, kOk, uid);
  }
}

}  // namespace

bool begin() {
  pinMode(TFT_BL_PIN, OUTPUT);
  digitalWrite(TFT_BL_PIN, HIGH);  // backlight on
  display_spi.begin(TFT_SCK_PIN, -1, TFT_MOSI_PIN, TFT_CS_PIN);
  tft.init(TFT_WIDTH, TFT_HEIGHT);
  tft.setSPISpeed(kSpiHz);
  tft.setRotation(0);
  tft.setTextWrap(false);
  draw_static();
  ready = true;
  return true;
}

void update(const State& state) {
  if (!ready) {
    return;
  }
  draw_weight(state);
  draw_raw(state);
  draw_nfc(state);
  shown = state;
  drawn = true;
}

}  // namespace display

#else  // no display configured

namespace display {

bool begin() { return false; }

void update(const State&) {}

}  // namespace display

#endif
