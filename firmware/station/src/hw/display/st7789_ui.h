// Shared by the ST7789 display files (st7789.cpp, areas.cpp, tag_card.cpp);
// not for other modules. Layout, top to bottom: title bar, status pills,
// weight card, tag card, footer. Each area is drawn into an off-screen canvas
// and copied in one go (no flicker), and only when its content changed.
#pragma once

#include "hw/display.h"

#if defined(STATION_DISPLAY_ST7789)

#include <Adafruit_GFX.h>

#include <cstddef>
#include <cstdint>

namespace display::st7789 {

constexpr int16_t kMargin = 12;  // keeps content off the rounded panel corners
constexpr int16_t kContentWidth = TFT_WIDTH - 2 * kMargin;
constexpr int16_t kRadius = 8;

// RGB565 colours.
constexpr uint16_t kBackground = 0x0000;
constexpr uint16_t kHeader = 0x10A6;  // dark blue
constexpr uint16_t kCard = 0x18E3;    // dark grey
constexpr uint16_t kBorder = 0x4208;  // mid grey
constexpr uint16_t kText = 0xFFFF;
constexpr uint16_t kMuted = 0x8410;   // grey
constexpr uint16_t kOk = 0x07E0;      // green
constexpr uint16_t kOkCard = 0x0160;  // dark green
constexpr uint16_t kWarn = 0xFD20;    // orange

// Layout: y position and height of each area.
constexpr int16_t kHeaderHeight = 34;
constexpr int16_t kStatusY = 42;
constexpr int16_t kStatusHeight = 20;
constexpr int16_t kWeightY = 70;
constexpr int16_t kWeightHeight = 84;
constexpr int16_t kTagY = 162;
constexpr int16_t kTagHeight = 78;
constexpr int16_t kFooterY = 246;
constexpr int16_t kFooterLineGap = 2;
constexpr int16_t kFooterLines = 3;
constexpr int16_t kFooterHeight = kFooterLines * 8 + (kFooterLines - 1) * kFooterLineGap;

// Built-in font (BSD, part of Adafruit GFX; the bundled FreeFonts are GPL and
// not used): 6 x 8 pixels per character (including spacing) at size 1.
constexpr int16_t kCharWidth = 6;
constexpr int16_t kCharHeight = 8;

// Text helpers (st7789.cpp).
int16_t text_width(const char* text, uint8_t size);
void print_at(Adafruit_GFX& gfx, int16_t x, int16_t y, uint8_t size, uint16_t color,
              const char* text);
void print_centered(Adafruit_GFX& gfx, int16_t y, uint8_t size, uint16_t color, const char* text);
// Largest size up to `max_size` that fits `width`; cut with ".." at size 1.
void print_fitted(GFXcanvas16& canvas, int16_t x, int16_t y, int16_t width, uint8_t max_size,
                  uint16_t color, const char* text);

// Copies a finished canvas to the screen at (kMargin, y) (st7789.cpp).
void blit(GFXcanvas16& canvas, int16_t y);

// Areas; each redraws only when what it shows changed, or with `force`
// (first update). `shown` is the state of the previous update.
void draw_status(const State& state, const State& shown, bool force);  // areas.cpp
void draw_weight(const State& state, const State& shown, bool force);  // areas.cpp
void draw_footer(const State& state, bool force);                      // areas.cpp
void draw_tag(const State& state, bool force);                         // tag_card.cpp

}  // namespace display::st7789

#endif  // STATION_DISPLAY_ST7789
