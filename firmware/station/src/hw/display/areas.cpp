// Status pills, weight card and footer of the ST7789 display.
#include "hw/display/st7789_ui.h"

#if defined(STATION_DISPLAY_ST7789)

#include <cstdio>
#include <cstring>

#include "backend_core.h"
#include "scale_core.h"
#include "wifi_core.h"

namespace display::st7789 {
namespace {

char shown_weight[16] = "";
char shown_reader[24] = "";
char shown_wifi[kContentWidth / kCharWidth + 1] = "";  // one footer line
char shown_server[kContentWidth / kCharWidth + 1] = "";

// One status pill: coloured dot and label.
void draw_pill(GFXcanvas16& canvas, int16_t x, int16_t width, uint16_t dot, const char* label) {
  const int16_t mid = kStatusHeight / 2;
  canvas.drawRoundRect(x, 0, width, kStatusHeight, mid, kBorder);
  canvas.fillCircle(x + mid, mid, 4, dot);
  print_at(canvas, x + kStatusHeight, mid - kCharHeight / 2, 1, kText, label);
}

}  // namespace

// Pill dot colour: green = working, orange = problem, grey = not set up.
void draw_status(const State& state, const State& shown, bool force) {
  if (!force && state.scale_ok == shown.scale_ok && state.nfc_ready == shown.nfc_ready &&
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
void draw_weight(const State& state, const State& shown, bool force) {
  char text[16];
  const bool valid = state.scale_ok && state.calibrated;
  scale::format_grams(state.grams, valid, text, sizeof(text));
  if (!force && state.scale_ok == shown.scale_ok && state.calibrated == shown.calibrated &&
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
    std::snprintf(hint, sizeof(hint), "not calibrated - raw %ld", static_cast<long>(state.raw));
    print_centered(canvas, kWeightHeight - 14, 1, kWarn, hint);
  } else if (state.scale_ok) {
    char raw[24];
    std::snprintf(raw, sizeof(raw), "raw %ld", static_cast<long>(state.raw));
    print_centered(canvas, kWeightHeight - 14, 1, kMuted, raw);
  } else {
    print_centered(canvas, kWeightHeight - 14, 1, kWarn, state.scale_error);
  }
  blit(canvas, kWeightY);
}

// Footer: Wi-Fi state (IP, failure reason), server state and the NFC reader.
void draw_footer(const State& state, bool force) {
  char wifi_line[sizeof(shown_wifi)];
  wifi::format_status_line(state.wifi, state.wifi_detail, wifi_line, sizeof(wifi_line));
  char server_line[sizeof(shown_server)];
  backend::format_status_line(state.server, state.server_detail, server_line, sizeof(server_line));
  if (!force && std::strcmp(state.nfc_reader, shown_reader) == 0 &&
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
  const bool server_problem = state.server == backend::LinkState::kOffline ||
                              state.server == backend::LinkState::kDisabled ||
                              state.server == backend::LinkState::kUpdating;
  const uint16_t server_color = state.server == backend::LinkState::kOnline ? kOk
                                : server_problem                            ? kWarn
                                                                            : kMuted;
  print_centered(canvas, kLine, 1, server_color, server_line);
  char reader[40];
  std::snprintf(reader, sizeof(reader), "Reader: %s", state.nfc_reader);
  print_centered(canvas, 2 * kLine, 1, kMuted, reader);
  blit(canvas, kFooterY);
}

}  // namespace display::st7789

#endif  // STATION_DISPLAY_ST7789
