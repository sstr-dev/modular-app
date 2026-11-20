// Pins and parts of the board the firmware is built for. Select the board
// with one flag in platformio.ini (`-D STATION_BOARD_<NAME>`); each file in
// boards/ defines
//   HX711_DOUT_PIN, HX711_SCK_PIN                 scale (always)
//   STATION_NFC_PN532, NFC_I2C_SDA/SCL_PIN        NFC reader (optional)
//   STATION_DISPLAY_ST7789, TFT_*                 display (optional)
// A missing STATION_NFC_* / STATION_DISPLAY_* builds without that part.
#pragma once

#if defined(STATION_BOARD_ESP32S3_DEVKITC)
#include "boards/esp32s3_devkitc.h"
#elif defined(STATION_BOARD_ESP32_DEVKIT)
#include "boards/esp32_devkit.h"
#else
#error "No board selected: add -D STATION_BOARD_<NAME> to build_flags (see board.h)"
#endif
