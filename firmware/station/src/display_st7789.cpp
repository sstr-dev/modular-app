// ST7789 SPI display (1.69", 240 x 280, portrait) on its own SPI bus, so
// display refreshes do not interfere with the NFC reader.
//
// Layout, top to bottom: title bar, status pills (scale, NFC, Wi-Fi), weight
// card, tag card (or the pairing code while pairing), footer (Wi-Fi, server,
// reader). Each dynamic area is drawn into an off-screen
// canvas and copied in one go (no flicker), and only when its content changed. Text uses the
// built-in GFX font (BSD, part of Adafruit GFX); the FreeFonts shipped with the library are
// GPL-licensed and therefore not used here.
#include "display.h"

#if defined(STATION_DISPLAY_ST7789)

#include <Adafruit_GFX.h>
#include <Adafruit_ST7789.h>
#include <Arduino.h>
#include <SPI.h>

#include <cstring>

#include "backend_core.h"
#include "nfc_core.h"
#include "scale_core.h"
#include "wifi_core.h"

namespace display {
namespace {

constexpr uint32_t kSpiHz = 40000000;
constexpr uint32_t kBacklightPwmHz = 5000;
constexpr uint8_t kBacklightBits = 8;
constexpr uint8_t kBacklightOn = 255;
constexpr uint8_t kBacklightDim = 24;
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

// Built-in font: 6 x 8 pixels per character (including spacing) at size 1.
constexpr int16_t kCharWidth = 6;
constexpr int16_t kCharHeight = 8;

SPIClass display_spi(HSPI);
Adafruit_ST7789 tft(&display_spi, TFT_CS_PIN, TFT_DC_PIN, TFT_RST_PIN);

bool ready = false;
screen::Level power = screen::Level::kOn;
bool drawn = false;  // first update draws everything
State shown;
char shown_weight[16] = "";
char shown_reader[24] = "";
char shown_wifi[kContentWidth / 6 + 1] = "";  // one footer line
char shown_server[kContentWidth / 6 + 1] = "";
char shown_tag[256] = "";  // signature of the tag card (see tag_signature)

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

// Copies a finished canvas to the screen at (kMargin, y).
void blit(GFXcanvas16& canvas, int16_t y) {
  if (canvas.getBuffer() != nullptr) {  // allocation can fail; skip the frame then
    tft.drawRGBBitmap(kMargin, y, canvas.getBuffer(), canvas.width(), canvas.height());
  }
}

void draw_static() {
  tft.fillScreen(kBackground);
  tft.fillRect(0, 0, TFT_WIDTH, kHeaderHeight, kHeader);
  print_centered(tft, (kHeaderHeight - 2 * kCharHeight) / 2 + 1, 2, kText, "Spool station");
}

// One status pill: coloured dot and label.
void draw_pill(GFXcanvas16& canvas, int16_t x, int16_t width, uint16_t dot, const char* label) {
  const int16_t mid = kStatusHeight / 2;
  canvas.drawRoundRect(x, 0, width, kStatusHeight, mid, kBorder);
  canvas.fillCircle(x + mid, mid, 4, dot);
  print_at(canvas, x + kStatusHeight, mid - kCharHeight / 2, 1, kText, label);
}

// Pill dot colour: green = working, orange = problem, grey = not set up.
void draw_status(const State& state) {
  if (drawn && state.scale_ok == shown.scale_ok && state.nfc_ready == shown.nfc_ready &&
      state.tag_present == shown.tag_present && state.wifi == shown.wifi) {
    return;
  }
  GFXcanvas16 canvas(kContentWidth, kStatusHeight);
  canvas.fillScreen(kBackground);
  // Three pills; labels up to 7 characters fit. Details are in the cards and
  // the footer.
  constexpr int16_t kGap = 6;
  const int16_t pill = (kContentWidth - 2 * kGap) / 3;
  draw_pill(canvas, 0, pill, state.scale_ok ? kOk : kWarn, "Scale");
  draw_pill(canvas, pill + kGap, pill, state.nfc_ready ? kOk : kWarn,
            state.nfc_ready && state.tag_present ? "NFC tag" : "NFC");
  const uint16_t wifi_dot = state.wifi == wifi::LinkState::kConnected    ? kOk
                            : state.wifi == wifi::LinkState::kConnecting ? kWarn
                                                                         : kMuted;
  draw_pill(canvas, 2 * (pill + kGap), pill, wifi_dot, "Wi-Fi");
  blit(canvas, kStatusY);
}

// Large weight, centred, with a smaller unit; raw value or error below.
void draw_weight(const State& state) {
  char text[16];
  const bool valid = state.scale_ok && state.calibrated;
  scale::format_grams(state.grams, valid, text, sizeof(text));
  if (drawn && state.scale_ok == shown.scale_ok && state.calibrated == shown.calibrated &&
      state.raw == shown.raw && state.stable == shown.stable && state.settling == shown.settling &&
      std::strcmp(state.scale_error, shown.scale_error) == 0 &&
      std::strcmp(text, shown_weight) == 0) {
    return;
  }
  std::strncpy(shown_weight, text, sizeof(shown_weight) - 1);
  char* unit = std::strchr(text, ' ');  // "1234.5 g" -> number + unit
  if (unit != nullptr) {
    *unit = '\0';
  }

  GFXcanvas16 canvas(kContentWidth, kWeightHeight);
  canvas.fillScreen(kBackground);
  canvas.fillRoundRect(0, 0, kContentWidth, kWeightHeight, kRadius, kCard);
  print_at(canvas, 10, 8, 1, kMuted, "WEIGHT");
  if (valid && (state.stable || state.settling)) {
    const char* tag = state.stable ? "STABLE" : "SETTLING...";
    print_at(canvas, kContentWidth - 10 - text_width(tag, 1), 8, 1, state.stable ? kOk : kWarn,
             tag);
  }

  // Size 5 fits "1234.5"; longer values ("-1234.5", "12345.6") drop to size 4.
  constexpr uint8_t kUnitSize = 2;
  constexpr int16_t kGap = 6;
  const int16_t unit_width = text_width("g", kUnitSize);
  uint8_t size = 5;
  if (text_width(text, size) + kGap + unit_width > kContentWidth - 16) {
    size = 4;
  }
  const int16_t number_width = text_width(text, size);
  const int16_t x = (kContentWidth - number_width - kGap - unit_width) / 2;
  const int16_t y = 22 + (5 - size) * kCharHeight / 2;  // same vertical centre for both sizes
  const uint16_t color = valid ? kText : kMuted;
  print_at(canvas, x, y, size, color, text);
  // Unit on the baseline of the number.
  print_at(canvas, x + number_width + kGap, y + (size - kUnitSize) * kCharHeight, kUnitSize, kMuted,
           "g");

  if (state.scale_ok && !state.calibrated) {
    char hint[40];
    snprintf(hint, sizeof(hint), "not calibrated - raw %ld", static_cast<long>(state.raw));
    print_centered(canvas, kWeightHeight - 14, 1, kWarn, hint);
  } else if (state.scale_ok) {
    char raw[24];
    snprintf(raw, sizeof(raw), "raw %ld", static_cast<long>(state.raw));
    print_centered(canvas, kWeightHeight - 14, 1, kMuted, raw);
  } else {
    print_centered(canvas, kWeightHeight - 14, 1, kWarn, state.scale_error);
  }
  blit(canvas, kWeightY);
}

// Pairing card: the code to enter under Administration > Devices.
void draw_pairing(GFXcanvas16& canvas, const char* code) {
  canvas.fillRoundRect(0, 0, kContentWidth, kTagHeight, kRadius, kCard);
  canvas.drawRoundRect(0, 0, kContentWidth, kTagHeight, kRadius, kWarn);
  print_at(canvas, 10, 8, 1, kWarn, "PAIRING CODE");
  char spaced[backend::kCodeBytes + 2];  // "123 456" reads easier
  snprintf(spaced, sizeof(spaced), "%.3s %s", code, std::strlen(code) > 3 ? code + 3 : "");
  print_centered(canvas, 24, 4, kText, spaced);
  print_centered(canvas, kTagHeight - 14, 1, kMuted, "Enter under Admin > Devices");
}

// Tag card: reader missing, waiting for a tag, or the UID of the tag.
// Text that fits `width` at the largest size up to `max_size`; cut with ".."
// at size 1 if even that is too long.
uint8_t fit_size(const char* text, int16_t width, uint8_t max_size) {
  for (uint8_t size = max_size; size > 1; --size) {
    if (text_width(text, size) <= width) {
      return size;
    }
  }
  return 1;
}

void print_fitted(GFXcanvas16& canvas, int16_t x, int16_t y, int16_t width, uint8_t max_size,
                  uint16_t color, const char* text) {
  const uint8_t size = fit_size(text, width, max_size);
  char cut[64];
  snprintf(cut, sizeof(cut), "%s", text);
  const auto max_chars = static_cast<size_t>((width + size) / (kCharWidth * size));
  if (std::strlen(cut) > max_chars && max_chars > 2) {
    cut[max_chars - 2] = '.';
    cut[max_chars - 1] = '.';
    cut[max_chars] = '\0';
  }
  print_at(canvas, x, y, size, color, cut);
}

// UID in large digits (two lines for 10-byte UIDs) with a status line below.
void draw_uid_card(GFXcanvas16& canvas, const char* uid, uint16_t status_color,
                   const char* status) {
  canvas.fillRoundRect(0, 0, kContentWidth, kTagHeight, kRadius, kOkCard);
  canvas.drawRoundRect(0, 0, kContentWidth, kTagHeight, kRadius, kOk);
  print_at(canvas, 10, 8, 1, kOk, "TAG");
  // Size 2 fits 17 characters; 10-byte UIDs (20 hex digits) take two lines.
  const size_t length = std::strlen(uid);
  if (length <= 17) {
    print_centered(canvas, 28, 2, kText, uid);
  } else {
    char first[nfc::kUidTextSize];
    const size_t half = length / 2;
    std::memcpy(first, uid, half);
    first[half] = '\0';
    print_centered(canvas, 20, 2, kText, first);
    print_centered(canvas, 38, 2, kText, uid + half);
  }
  print_centered(canvas, kTagHeight - 14, 1, status_color, status);
}

// Spool or profile of the tag: colour dot, name, material and remaining weight.
void draw_owner_card(GFXcanvas16& canvas, const backend::ScanReply& scan, const char* uid) {
  const uint16_t accent = scan.has_color ? backend::rgb565(scan.color_rgb) : kOk;
  canvas.fillRoundRect(0, 0, kContentWidth, kTagHeight, kRadius, kOkCard);
  canvas.drawRoundRect(0, 0, kContentWidth, kTagHeight, kRadius, kOk);
  int16_t x = 10;
  if (scan.has_color) {
    constexpr int16_t kDot = 13;
    canvas.fillCircle(10 + kDot, kTagHeight / 2 - 4, kDot, accent);
    canvas.drawCircle(10 + kDot, kTagHeight / 2 - 4, kDot, kText);  // visible on black filament
    x = 10 + 2 * kDot + 10;
  }
  const int16_t width = kContentWidth - x - 10;
  print_at(canvas, x, 8, 1, kOk, scan.kind == backend::ScanKind::kSpool ? "SPOOL" : "PROFILE");
  print_fitted(canvas, x, 22, width, 2, kText, scan.title[0] != '\0' ? scan.title : "(no name)");
  char detail[48];
  backend::format_scan_detail(scan, detail, sizeof(detail));
  print_fitted(canvas, x, 44, width, 2, kText, detail);
  print_at(canvas, x, kTagHeight - 14, 1, kMuted, uid);
}

void draw_unknown_card(GFXcanvas16& canvas, const char* uid) {
  canvas.fillRoundRect(0, 0, kContentWidth, kTagHeight, kRadius, kCard);
  canvas.drawRoundRect(0, 0, kContentWidth, kTagHeight, kRadius, kWarn);
  print_at(canvas, 10, 8, 1, kWarn, "UNKNOWN TAG");
  print_centered(canvas, 26, 2, kText, uid);
  print_centered(canvas, kTagHeight - 14, 1, kMuted, "Assign it in the scan list");
}

// Card signature: redraw only when what the card shows changes.
void tag_signature(const State& state, char* out, size_t out_size) {
  const bool relevant = state.tag_present && std::strcmp(state.scan_uid, state.tag_uid) == 0;
  const backend::ScanReply* scan = relevant ? state.scan : nullptr;
  snprintf(out, out_size, "%d|%d|%d|%s|%s|%d|%s|%s|%lu|%d|%.0f|%s|%s", state.nfc_ready ? 1 : 0,
           state.server == backend::LinkState::kPairing ? 1 : 0, state.tag_present ? 1 : 0,
           state.tag_present ? state.tag_uid : "",
           state.server == backend::LinkState::kPairing ? state.pairing_code : "",
           relevant ? static_cast<int>(state.scan_state) : -1, scan ? scan->title : "",
           scan ? scan->material : "", scan ? static_cast<unsigned long>(scan->color_rgb) : 0UL,
           scan ? static_cast<int>(scan->kind) : -1,
           scan && scan->has_remaining ? static_cast<double>(scan->remaining_g) : -1.0,
           relevant ? state.scan_failure : "", scan ? scan->error : "");
}

// Tag card: pairing code, reader missing, waiting for a tag, or the tag with
// what the server knows about it.
void draw_tag(const State& state) {
  char signature[sizeof(shown_tag)];
  tag_signature(state, signature, sizeof(signature));
  if (drawn && std::strcmp(signature, shown_tag) == 0) {
    return;
  }
  std::memcpy(shown_tag, signature, sizeof(shown_tag));

  GFXcanvas16 canvas(kContentWidth, kTagHeight);
  canvas.fillScreen(kBackground);
  if (state.server == backend::LinkState::kPairing) {
    draw_pairing(canvas, state.pairing_code);
  } else if (!state.nfc_ready) {
    canvas.fillRoundRect(0, 0, kContentWidth, kTagHeight, kRadius, kCard);
    canvas.drawRoundRect(0, 0, kContentWidth, kTagHeight, kRadius, kWarn);
    print_centered(canvas, 24, 2, kWarn, "No NFC reader");
    print_centered(canvas, 52, 1, kMuted, "check wiring and I2C switches");
  } else if (!state.tag_present) {
    canvas.drawRoundRect(0, 0, kContentWidth, kTagHeight, kRadius, kBorder);
    print_centered(canvas, 22, 2, kMuted, "Place a spool");
    print_centered(canvas, 46, 2, kMuted, "on the reader");
  } else {
    const char* uid = state.tag_uid;
    const bool relevant = std::strcmp(state.scan_uid, uid) == 0;
    const backend::ScanState lookup = relevant ? state.scan_state : backend::ScanState::kNone;
    if (lookup == backend::ScanState::kDone && state.scan != nullptr) {
      const backend::ScanReply& scan = *state.scan;
      switch (scan.kind) {
        case backend::ScanKind::kSpool:
        case backend::ScanKind::kProfile:
          draw_owner_card(canvas, scan, uid);
          break;
        case backend::ScanKind::kUnknown:
          draw_unknown_card(canvas, uid);
          break;
        case backend::ScanKind::kError:
          draw_uid_card(canvas, uid, kWarn, scan.error[0] != '\0' ? scan.error : "lookup failed");
          break;
      }
    } else if (lookup == backend::ScanState::kFailed) {
      char status[40];
      snprintf(status, sizeof(status), "Not looked up: %s", state.scan_failure);
      draw_uid_card(canvas, uid, kWarn, status);
    } else if (lookup == backend::ScanState::kPending) {
      draw_uid_card(canvas, uid, kMuted, "Looking up...");
    } else {
      char bytes[24];
      snprintf(bytes, sizeof(bytes), "%u-byte UID", static_cast<unsigned>(std::strlen(uid) / 2));
      draw_uid_card(canvas, uid, kMuted, bytes);
    }
  }
  blit(canvas, kTagY);
}

// Footer: Wi-Fi state (IP, failure reason), server state and the NFC reader.
void draw_footer(const State& state) {
  char wifi_line[sizeof(shown_wifi)];
  wifi::format_status_line(state.wifi, state.wifi_detail, wifi_line, sizeof(wifi_line));
  char server_line[sizeof(shown_server)];
  backend::format_status_line(state.server, state.server_detail, server_line, sizeof(server_line));
  if (drawn && std::strcmp(state.nfc_reader, shown_reader) == 0 &&
      std::strcmp(wifi_line, shown_wifi) == 0 && std::strcmp(server_line, shown_server) == 0) {
    return;
  }
  std::strncpy(shown_reader, state.nfc_reader, sizeof(shown_reader) - 1);
  std::strncpy(shown_wifi, wifi_line, sizeof(shown_wifi) - 1);
  std::strncpy(shown_server, server_line, sizeof(shown_server) - 1);
  GFXcanvas16 canvas(kContentWidth, kFooterHeight);
  canvas.fillScreen(kBackground);
  constexpr int16_t kLine = kCharHeight + kFooterLineGap;
  const uint16_t wifi_color = state.wifi == wifi::LinkState::kConnecting ? kWarn : kMuted;
  print_centered(canvas, 0, 1, wifi_color, wifi_line);
  const bool server_problem =
      state.server == backend::LinkState::kOffline || state.server == backend::LinkState::kDisabled;
  const uint16_t server_color = state.server == backend::LinkState::kOnline ? kOk
                                : server_problem                            ? kWarn
                                                                            : kMuted;
  print_centered(canvas, kLine, 1, server_color, server_line);
  char reader[40];
  snprintf(reader, sizeof(reader), "Reader: %s", state.nfc_reader);
  print_centered(canvas, 2 * kLine, 1, kMuted, reader);
  blit(canvas, kFooterY);
}

}  // namespace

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
  draw_status(state);
  draw_weight(state);
  draw_tag(state);
  draw_footer(state);
  shown = state;
  drawn = true;
}

}  // namespace display

#else  // no display configured

namespace display {

bool begin() { return false; }

void update(const State&) {}

void set_power(screen::Level) {}

}  // namespace display

#endif
