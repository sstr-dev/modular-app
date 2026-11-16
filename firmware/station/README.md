# Spool station firmware

ESP32 firmware for the spool station: scale (HX711 + load cell), NFC tag
detection (PN532 for now; PN5180 for ISO 15693 tags follows) and an ST7789
display; the connection to the backend follows. Built with
[PlatformIO](https://platformio.org/); the Arduino framework keeps sketches from
the Arduino IDE portable.

Current state: **bring-up only.** The firmware prints measurements over
serial; it does not talk to the backend yet.

## Layout

| Path | Content |
|---|---|
| `platformio.ini` | Environments `esp32s3`, `esp32` (devices) and `native` (tests on the PC), pins, libraries |
| `src/main.cpp` | Firmware entry point (hardware access) |
| `src/nfc_reader.h`, `src/nfc_*.cpp` | NFC reader interface; one implementation per reader, chosen by build flag (`STATION_NFC_PN532`), `nfc_none.cpp` without reader |
| `lib/scale_core/` | Hardware-free scale logic (median, calibration, remaining weight), shared with the tests |
| `src/display.h`, `src/display_st7789.cpp` | Display (build flag `STATION_DISPLAY_ST7789`; without it the functions do nothing) |
| `lib/nfc_core/` | Hardware-free NFC logic (UID format, tag arrived/removed) |
| `test/test_native_*/` | Unity tests run on the PC (`pio test -e native`) |
| `test/test_esp32_*/` | Unity tests run on the device (`pio test -e esp32s3`), none yet |

Keep logic that does not need hardware in `lib/` so it can be tested natively.

## Setup (Linux)

1. Install PlatformIO Core: `uv tool install platformio` (or `pipx install platformio`).
2. Serial access: add the user to the `uucp` group (Arch) or `dialout` (Debian/Ubuntu)
   and install the PlatformIO udev rules (`99-platformio-udev.rules`), then log in again.
3. Editor: any with clangd. VSCodium/VS Code: install the recommended extension
   `llvm-vs-code-extensions.vscode-clangd`; the workspace settings pass
   `--query-driver` for the ESP toolchain, and `.vscode/tasks.json` has
   `Firmware: …` tasks (test, build, upload, serial monitor).
4. Once after cloning (and after changing libraries or build flags):
   `pio run -e esp32s3 -t compiledb` (writes `compile_commands.json`, ignored by git)
   and `pio test -e native` (fetches Unity, used by `test/compile_flags.txt`).
   `.clangd` and `.clang-format` (Google style, 100 columns) hold the editor settings.

## Commands

Run in `firmware/station/`:

```
pio test -e native            # logic tests on the PC
pio run -e esp32s3            # build
pio run -e esp32s3 -t upload  # build and flash
pio device monitor            # serial console, 115200 baud
```

Without `-e`, `pio run` uses the default environment `esp32s3`.

The first ESP32 build downloads the toolchain into `~/.platformio`.

If the upload does not connect: hold BOOT, press and release RESET, release BOOT,
upload again. With several boards connected, pass `--upload-port /dev/ttyUSB0`.

## Boards

| Environment | Board | Notes |
|---|---|---|
| `esp32s3` (default) | ESP32-S3-DevKitC-1 N16R8: 16 MB flash, 8 MB octal PSRAM | Flash over the USB-C port labelled COM/UART. Not usable: GPIO 26–32 (flash), 35–37 (PSRAM), 19/20 (native USB), 43/44 (UART0); strapping pins 0, 3, 45, 46 |
| `esp32` | ESP32-WROOM-32 (4 MB flash, no PSRAM) | Strapping pins 0, 2, 5, 12, 15; GPIO 6–11 flash; 34–39 input only |

At boot the firmware prints chip, flash and PSRAM size; an N16R8 should report
16 MB flash and about 8 MB PSRAM. PSRAM `0` means the memory settings in
`platformio.ini` do not match the board.

## Wiring: HX711

| HX711 | ESP32 |
|---|---|
| VCC | 3V3 (logic levels then match the ESP32) |
| GND | GND |
| DT (DOUT) | `esp32s3`: GPIO 4, `esp32`: GPIO 32 (`HX711_DOUT_PIN`) |
| SCK | `esp32s3`: GPIO 5, `esp32`: GPIO 33 (`HX711_SCK_PIN`) |

Load cell to HX711: E+/E- (excitation, usually red/black), A+/A- (signal, usually
green/white). Colours vary between cells; if the weight goes negative when loaded,
swap A+ and A-. Pins are set per environment in `platformio.ini` (`build_flags`).
Set the HX711 RATE pin to 10 Hz if the board exposes it (less noise).

## Wiring: PN532 (I2C)

Set the module's interface switches to I2C (on the common red V3 boards:
switch 1 ON, switch 2 OFF; the board print wins). IRQ and RSTO stay unconnected.

| PN532 | ESP32-S3 (`esp32s3`) |
|---|---|
| VCC | 3V3 |
| GND | GND |
| SDA | GPIO 17 (`NFC_I2C_SDA_PIN`) |
| SCL | GPIO 18 (`NFC_I2C_SCL_PIN`) |

The PN532 reads ISO 14443A tags only (NTAG, MIFARE UID); ICODE SLIX/SLIX2
(ISO 15693) need the PN5180. At boot the firmware prints `# nfc: PN532 v1.6` (or
`PN532 (not found) (disabled)`); a tag prints `# nfc: tag <UID> (<n> bytes)` once,
`# nfc: removed` when it is taken away. The UID is upper-case hex without
separators, as stored by the backend.

## Wiring: display (ST7789, 240 x 280)

1.69" SPI display on its own SPI bus, separate from the NFC reader.

| Display | ESP32-S3 (`esp32s3`) |
|---|---|
| VCC | 3V3 |
| GND | GND |
| SCL | GPIO 39 (`TFT_SCK_PIN`) |
| SDA | GPIO 40 (`TFT_MOSI_PIN`) |
| CS | GPIO 41 (`TFT_CS_PIN`) |
| DC | GPIO 42 (`TFT_DC_PIN`) |
| RST | GPIO 2 (`TFT_RST_PIN`) |
| BL | GPIO 1 (`TFT_BL_PIN`, switched on at boot) |

The screen shows the weight, the raw value (or "HX711 not ready"), the NFC reader
and the UID of the tag on the reader. At boot the firmware prints
`# display: ST7789 240x280`. If colours look inverted, the panel needs
`invertDisplay(false)`; if the picture is shifted, the panel offset differs from
the library default (20 rows for 280-row panels).

## Scale bring-up and calibration

The firmware prints `raw:<value>,grams:<value>` up to twice per second (median of
five readings). This format works in `pio device monitor` and in the Arduino IDE 2
serial plotter.

Commands over serial (with newline):

| Command | Effect |
|---|---|
| `t` | Tare: empty scale becomes the zero point |
| `c <grams>` | Calibrate with a known weight on the scale, e.g. `c 500` |
| `p` | Print offset and factor |
| `s` | Serial scale output on/off (e.g. to watch NFC events only); the display keeps updating |

Order: empty scale → `t` → put a known weight on it → `c <grams>`. Tare and factor
are stored in flash (NVS) and survive a reboot. Use a weight in the range of a
spool (500–1000 g) and let the reading settle before calibrating.

## Libraries

| Library | License |
|---|---|
| `bogde/HX711` 0.7.5 | MIT |
| `adafruit/Adafruit PN532` 1.3.4 | BSD (keep the copyright notice in binary distributions) |
| `adafruit/Adafruit BusIO` 1.17 (dependency) | MIT |
| `adafruit/Adafruit GFX Library` 1.13 | BSD |
| `adafruit/Adafruit ST7735 and ST7789 Library` 1.12 | MIT |

Check the license of every new library before adding it (the repository is MIT).
