// ESP32-S3-DevKitC-1 N16R8 (16 MB QIO flash, 8 MB octal PSRAM): target board.
// Flash over the "COM"/"UART" USB-C port (USB-serial bridge).
// Do not use GPIO 26-32 (flash), 35-37 (octal PSRAM), 19/20 (native USB),
// 43/44 (UART0) or the strapping pins 0, 3, 45, 46.
#pragma once

// Scale: HX711 (README "Wiring: HX711").
#define HX711_DOUT_PIN 4
#define HX711_SCK_PIN 5

// NFC reader: PN532 over I2C (module DIP switches set to I2C).
#define STATION_NFC_PN532
#define NFC_I2C_SDA_PIN 17
#define NFC_I2C_SCL_PIN 18

// Display: ST7789 1.69" 240x280 on its own SPI bus (HSPI).
#define STATION_DISPLAY_ST7789
#define TFT_WIDTH 240
#define TFT_HEIGHT 280
#define TFT_SCK_PIN 39
#define TFT_MOSI_PIN 40
#define TFT_CS_PIN 41
#define TFT_DC_PIN 42
#define TFT_RST_PIN 2
#define TFT_BL_PIN 1
