// ST7789 SPI display (1.69", 240 x 280, portrait) on its own SPI bus, so
// display refreshes do not interfere with the NFC reader. This file owns the
// panel (SPI, backlight, power) and the text helpers; the areas are drawn in
// areas.cpp and tag_card.cpp.
#include "hw/display/st7789_ui.h"

#if defined(STATION_DISPLAY_ST7789)

#include <Adafruit_ST7789.h>
#include <Arduino.h>
#include <SPI.h>

#include <cstdio>
#include <cstring>

namespace display {
namespace st7789 {
namespace {

constexpr uint32_t kSpiHz = 40000000;
constexpr uint32_t kBacklightPwmHz = 5000;
constexpr uint8_t kBacklightBits = 8;
constexpr uint8_t kBacklightOn = 255;
constexpr uint8_t kBacklightDim = 24;

SPIClass display_spi(HSPI);
Adafruit_ST7789 tft(&display_spi, TFT_CS_PIN, TFT_DC_PIN, TFT_RST_PIN);

bool ready = false;
screen::Level power = screen::Level::kOn;
bool drawn = false;  // first update draws everything
State shown;

void draw_static() {
  tft.fillScreen(kBackground);
  tft.fillRect(0, 0, TFT_WIDTH, kHeaderHeight, kHeader);
  print_centered(tft, (kHeaderHeight - 2 * kCharHeight) / 2 + 1, 2, kText, "Spool station");
}

uint8_t fit_size(const char* text, int16_t width, uint8_t max_size) {
  for (uint8_t size = max_size; size > 1; --size) {
    if (text_width(text, size) <= width) {
      return size;
    }
  }
  return 1;
}

}  // namespace

int16_t text_width(const char* text, uint8_t size) {
  const auto length = static_cast<int16_t>(std::strlen(text));
  return length == 0 ? 0 : length * kCharWidth * size - size;  // no trailing gap
}

void print_at(Adafruit_GFX& gfx, int16_t x, int16_t y, uint8_t size, uint16_t color,
              const char* text) {
  gfx.setTextWrap(false);
  gfx.setTextSize(size);
  gfx.setTextColor(color);
  gfx.setCursor(x, y);
  gfx.print(text);
}

void print_centered(Adafruit_GFX& gfx, int16_t y, uint8_t size, uint16_t color, const char* text) {
  print_at(gfx, (gfx.width() - text_width(text, size)) / 2, y, size, color, text);
}

void print_fitted(GFXcanvas16& canvas, int16_t x, int16_t y, int16_t width, uint8_t max_size,
                  uint16_t color, const char* text) {
  const uint8_t size = fit_size(text, width, max_size);
  char cut[64];
  std::snprintf(cut, sizeof(cut), "%s", text);
  const auto max_chars = static_cast<size_t>((width + size) / (kCharWidth * size));
  if (std::strlen(cut) > max_chars && max_chars > 2) {
    cut[max_chars - 2] = '.';
    cut[max_chars - 1] = '.';
    cut[max_chars] = '\0';
  }
  print_at(canvas, x, y, size, color, cut);
}

void blit(GFXcanvas16& canvas, int16_t y) {
  if (canvas.getBuffer() != nullptr) {  // allocation can fail; skip the frame then
    tft.drawRGBBitmap(kMargin, y, canvas.getBuffer(), canvas.width(), canvas.height());
  }
}

}  // namespace st7789

using namespace st7789;

bool begin() {
  // Backlight via PWM (BLK: high = on, low = off), so it can be dimmed.
  ledcAttach(TFT_BL_PIN, kBacklightPwmHz, kBacklightBits);
  ledcWrite(TFT_BL_PIN, kBacklightOn);
  display_spi.begin(TFT_SCK_PIN, -1, TFT_MOSI_PIN, TFT_CS_PIN);
  tft.init(TFT_WIDTH, TFT_HEIGHT);
  tft.setSPISpeed(kSpiHz);
  tft.setRotation(0);
  tft.setTextWrap(false);
  draw_static();
  ready = true;
  return true;
}

void set_power(screen::Level level) {
  if (!ready || level == power) {
    return;
  }
  if (power == screen::Level::kOff) {
    tft.enableDisplay(true);
  }
  switch (level) {
    case screen::Level::kOn:
      ledcWrite(TFT_BL_PIN, kBacklightOn);
      break;
    case screen::Level::kDim:
      ledcWrite(TFT_BL_PIN, kBacklightDim);
      break;
    case screen::Level::kOff:
      ledcWrite(TFT_BL_PIN, 0);
      tft.enableDisplay(false);
      break;
  }
  power = level;
}

void update(const State& state) {
  if (!ready) {
    return;
  }
  const bool force = !drawn;
  draw_status(state, shown, force);
  draw_weight(state, shown, force);
  draw_tag(state, force);
  draw_footer(state, force);
  shown = state;
  drawn = true;
}

}  // namespace display

#endif  // STATION_DISPLAY_ST7789
