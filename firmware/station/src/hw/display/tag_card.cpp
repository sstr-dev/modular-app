// Tag card of the ST7789 display: firmware update progress, pairing code,
// missing reader, "place a spool", or the tag on the reader with what the
// server knows about it (spool/profile, unknown tag, lookup state).
#include "hw/display/st7789_ui.h"

#if defined(STATION_DISPLAY_ST7789)

#include <cstdio>
#include <cstring>

#include "backend_core.h"
#include "nfc_core.h"

namespace display::st7789 {
namespace {

char shown_tag[256] = "";  // signature of the card (see signature())

// Background and frame shared by all cards.
void frame(GFXcanvas16& canvas, uint16_t fill, uint16_t border) {
  canvas.fillRoundRect(0, 0, kContentWidth, kTagHeight, kRadius, fill);
  canvas.drawRoundRect(0, 0, kContentWidth, kTagHeight, kRadius, border);
}

// Pairing card: the code to enter under Administration > Devices.
void draw_pairing(GFXcanvas16& canvas, const char* code) {
  frame(canvas, kCard, kWarn);
  print_at(canvas, 10, 8, 1, kWarn, "PAIRING CODE");
  char spaced[backend::kCodeBytes + 2];  // "123 456" reads easier
  std::snprintf(spaced, sizeof(spaced), "%.3s %s", code, std::strlen(code) > 3 ? code + 3 : "");
  print_centered(canvas, 24, 4, kText, spaced);
  print_centered(canvas, kTagHeight - 14, 1, kMuted, "Enter under Admin > Devices");
}

// Firmware update: progress ("42%", "restarting") instead of the tag.
void draw_update(GFXcanvas16& canvas, const char* detail) {
  frame(canvas, kCard, kWarn);
  print_at(canvas, 10, 8, 1, kWarn, "UPDATING FIRMWARE");
  print_centered(canvas, 26, 3, kText, detail[0] != '\0' ? detail : "...");
  print_centered(canvas, kTagHeight - 14, 1, kMuted, "Keep the station powered");
}

void draw_no_reader(GFXcanvas16& canvas) {
  frame(canvas, kCard, kWarn);
  print_centered(canvas, 24, 2, kWarn, "No NFC reader");
  print_centered(canvas, 52, 1, kMuted, "check wiring and I2C switches");
}

void draw_waiting(GFXcanvas16& canvas) {
  canvas.drawRoundRect(0, 0, kContentWidth, kTagHeight, kRadius, kBorder);
  print_centered(canvas, 22, 2, kMuted, "Place a spool");
  print_centered(canvas, 46, 2, kMuted, "on the reader");
}

// UID in large digits (two lines for 10-byte UIDs) with a status line below.
void draw_uid_card(GFXcanvas16& canvas, const char* uid, uint16_t status_color,
                   const char* status) {
  frame(canvas, kOkCard, kOk);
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
  frame(canvas, kOkCard, kOk);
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
  frame(canvas, kCard, kWarn);
  print_at(canvas, 10, 8, 1, kWarn, "UNKNOWN TAG");
  print_centered(canvas, 26, 2, kText, uid);
  print_centered(canvas, kTagHeight - 14, 1, kMuted, "Assign it in the scan list");
}

// The tag on the reader and the state of its server lookup.
void draw_tag_on_reader(GFXcanvas16& canvas, const State& state) {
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
    std::snprintf(status, sizeof(status), "Not looked up: %s", state.scan_failure);
    draw_uid_card(canvas, uid, kWarn, status);
  } else if (lookup == backend::ScanState::kPending) {
    draw_uid_card(canvas, uid, kMuted, "Looking up...");
  } else {
    char bytes[24];
    std::snprintf(bytes, sizeof(bytes), "%u-byte UID", static_cast<unsigned>(std::strlen(uid) / 2));
    draw_uid_card(canvas, uid, kMuted, bytes);
  }
}

// Everything the card shows in one string: redraw only when it changes.
void signature(const State& state, char* out, size_t out_size) {
  const bool relevant = state.tag_present && std::strcmp(state.scan_uid, state.tag_uid) == 0;
  const backend::ScanReply* scan = relevant ? state.scan : nullptr;
  const bool updating = state.server == backend::LinkState::kUpdating;
  std::snprintf(
      out, out_size, "%d|%d|%d|%s|%s|%s|%d|%s|%s|%lu|%d|%.0f|%s|%s", state.nfc_ready ? 1 : 0,
      state.server == backend::LinkState::kPairing ? 1
      : updating                                   ? 2
                                                   : 0,
      state.tag_present ? 1 : 0, state.tag_present ? state.tag_uid : "",
      state.server == backend::LinkState::kPairing ? state.pairing_code : "",
      updating ? state.server_detail : "", relevant ? static_cast<int>(state.scan_state) : -1,
      scan ? scan->title : "", scan ? scan->material : "",
      scan ? static_cast<unsigned long>(scan->color_rgb) : 0UL,
      scan ? static_cast<int>(scan->kind) : -1,
      scan && scan->has_remaining ? static_cast<double>(scan->remaining_g) : -1.0,
      relevant ? state.scan_failure : "", scan ? scan->error : "");
}

}  // namespace

void draw_tag(const State& state, bool force) {
  char current[sizeof(shown_tag)];
  signature(state, current, sizeof(current));
  if (!force && std::strcmp(current, shown_tag) == 0) {
    return;
  }
  std::memcpy(shown_tag, current, sizeof(shown_tag));

  GFXcanvas16 canvas(kContentWidth, kTagHeight);
  canvas.fillScreen(kBackground);
  if (state.server == backend::LinkState::kUpdating) {
    draw_update(canvas, state.server_detail);
  } else if (state.server == backend::LinkState::kPairing) {
    draw_pairing(canvas, state.pairing_code);
  } else if (!state.nfc_ready) {
    draw_no_reader(canvas);
  } else if (!state.tag_present) {
    draw_waiting(canvas);
  } else {
    draw_tag_on_reader(canvas, state);
  }
  blit(canvas, kTagY);
}

}  // namespace display::st7789

#endif  // STATION_DISPLAY_ST7789
