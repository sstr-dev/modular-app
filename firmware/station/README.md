# Spool station firmware

ESP32 firmware for the spool station: scale (HX711 + load cell), NFC tag
detection (PN532 for now; PN5180 for ISO 15693 tags follows) and an ST7789
display, connected to the server over Wi-Fi (pairing and heartbeat, see
[Devices](../../docs/devices.md)). Built with
[PlatformIO](https://platformio.org/); the Arduino framework keeps sketches from
the Arduino IDE portable.

Current state: **bring-up.** The firmware prints measurements over serial and
pairs with the server; weighing spools through the server follows.

## Layout

| Path | Content |
|---|---|
| `platformio.ini` | Environments `esp32s3`, `esp32` (devices) and `native` (tests on the PC), pins, libraries |
| `src/main.cpp` | Firmware entry point (hardware access) |
| `src/nfc_reader.h`, `src/nfc_*.cpp` | NFC reader interface; one implementation per reader, chosen by build flag (`STATION_NFC_PN532`), `nfc_none.cpp` without reader |
| `lib/scale_core/` | Hardware-free scale logic (median, calibration, remaining weight), shared with the tests |
| `src/display.h`, `src/display_st7789.cpp` | Display (build flag `STATION_DISPLAY_ST7789`; without it the functions do nothing) |
| `lib/nfc_core/` | Hardware-free NFC logic (UID format, tag arrived/removed) |
| `lib/screen_core/` | Hardware-free display power logic (dim/off after inactivity) |
| `src/wifi_link.h`, `src/wifi_link.cpp` | Wi-Fi connection with the credentials stored in NVS (command `w`) |
| `lib/wifi_core/` | Hardware-free Wi-Fi logic (parsing and checking `w` arguments) |
| `src/backend_link.h`, `src/backend_link.cpp` | Server connection in its own task: pairing, token, heartbeat (command `u`) |
| `lib/backend_core/` | Hardware-free server logic (URL check, device API JSON, retry delays) |
| `src/station_api.h`, `src/station_api.cpp` | Local HTTP server (port 80): status page, PIN-protected settings, signed server requests |
| `lib/api_core/` | Hardware-free logic of the signed requests (signature text, clock, replay protection, tag read answer) |
| `lib/page_core/` | Hardware-free logic of the local page (HTML, PIN lockout, sessions, cookies) |
| `src/local_pin.h`, `src/local_pin.cpp` | PBKDF2 hash of the settings PIN in NVS |
| `src/version.h` | Firmware version sent with each heartbeat |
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
   `Firmware: …` tasks (test, build, upload, upload + monitor, serial monitor).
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
| VCC | 3V3 (see below) |
| GND | GND |
| DT (DOUT) | `esp32s3`: GPIO 4, `esp32`: GPIO 32 (`HX711_DOUT_PIN`) |
| SCK | `esp32s3`: GPIO 5, `esp32`: GPIO 33 (`HX711_SCK_PIN`) |

Load cell to HX711 (header `J1`/`P2`, channel A):

| Load cell wire | HX711 |
|---|---|
| red | E+ (excitation) |
| black | E- |
| white | A- (signal) |
| green | A+ |

B-/B+ stay unconnected. Colours vary between cells; if the weight goes negative
when loaded, swap A+ and A-. Pins are set per environment in `platformio.ini`
(`build_flags`).

The common green HX711 boards have a single VCC pin that powers both the analog
part and the logic, so DT is driven at VCC level. Power them from **3V3**: at 5 V,
DT would carry 5 V into an ESP32 input, which is not 5 V tolerant. The load cell
then runs below its recommended 5 V excitation; the signal is smaller but the
24-bit ADC should still give sub-gram resolution. These boards tie RATE to GND (10 Hz,
less noise), so there is nothing to set. Boards with a separate VDD pin may take
5 V on VCC and 3V3 on VDD.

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

If the reader is "not found": swapped SDA/SCL wires are the most common cause
(the PN532 answers at I2C address 0x24 only with the right order). A PN532 that
was left mid-command can hold SCL low across an ESP reset; then only unplugging
the power helps. Serial output goes to the COM/UART port; on the native USB port
(`/dev/ttyACM*`, "USB JTAG/serial") nothing appears unless the firmware is built
with `-D ARDUINO_USB_CDC_ON_BOOT=1`.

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
| BL | GPIO 1 (`TFT_BL_PIN`, PWM: full, dimmed or off) |

The screen shows, top to bottom: status pills for scale, NFC reader and Wi-Fi
(green = working, orange = no data / no reader / not connected, grey = Wi-Fi not
set up), the weight in large digits with the raw
value (or the scale connection problem), a tag card ("Place a spool on the reader", the UID
of the tag on the reader, "No NFC reader", or the pairing code while the
station pairs with the server) and a footer with the Wi-Fi state
(`Wi-Fi: <ip>`, `Wi-Fi: <ssid>...` or the failure reason in orange while
connecting, `Wi-Fi: not set up`), the server state (`Server: online` in green,
`offline (<reason>)` or `device disabled` in orange, `pairing`, `waiting for
Wi-Fi`, `not set up`) and the reader name. Only areas
whose content changed are redrawn. Text uses the built-in GFX font (BSD); the
FreeFonts in Adafruit GFX are GPL-licensed and not used. At boot the firmware prints
`# display: ST7789 240x280`. If colours look inverted, the panel needs
`invertDisplay(false)`; if the picture is shifted, the panel offset differs from
the library default (20 rows for 280-row panels).

**Display timeout:** without activity the backlight dims after half the timeout
and the display goes off after the full timeout (default 60 s: dim after 30 s,
off after 60 s). It wakes on a tag arriving or leaving, a weight change of 5 g or
more (placing or lifting a spool; drift and noise do not count), a scale status
change and any serial command. The screen keeps being drawn while off, so it is
current when it wakes. Set the timeout with `d <seconds>`; `d 0` keeps it on.

## Scale bring-up and calibration

The firmware prints `raw:<value>,grams:<value>` (unfiltered) up to twice per second (median of
five readings). This format works in `pio device monitor` and in the Arduino IDE 2
serial plotter.

The connection is checked with every reading. `# scale: <status>` is printed at
boot and whenever it changes, and the display shows the reason:

| Status | Meaning |
|---|---|
| `ok` | HX711 answers with plausible readings |
| `HX711 not connected` | DT never goes low within 300 ms: HX711 missing, unpowered or DT not wired (DT uses the internal pull-up) |
| `HX711 DT stuck - check wiring` | Most readings are exactly 0 or -1: DT shorted to GND or SCK not wired |
| `Load cell missing or overload` | Most readings sit at the ADC limit: load cell (E+/E-/A+/A-) not connected or overloaded |

Plugging the HX711 or the load cell in while running is detected at the next
reading (twice per second). `t` and `c` refuse to run while the status is not `ok`.

Commands over serial (with newline):

| Command | Effect |
|---|---|
| `t` | Tare: empty scale becomes the zero point |
| `c <grams>` | Calibrate with a known weight on the scale, e.g. `c 500` |
| `p` | Print offset and factor |
| `s` | Serial scale output on/off (e.g. to watch NFC events only); the display keeps updating |
| `a` | Auto-tare on/off (default on, stored in flash) |
| `d <seconds>` | Display timeout (default 60, `0` = always on, max 3600, stored in flash) |
| `w` | Wi-Fi status (stored SSID, connected, IP, signal) |
| `w <ssid> [<password>]` | Store Wi-Fi credentials and connect, see [Wi-Fi](#wi-fi) |
| `w -` | Remove the stored Wi-Fi credentials |
| `u` | Server status (URL, paired, online/offline, pairing code) |
| `u <url>` | Server URL, e.g. `u https://farm.example.org`, see [Server](#server) |
| `u -` | Remove the server URL |
| `u unpair` | Forget the device token, command key and page PIN; pair again |
| `n` | NFC check: whether the reader answers and a tag is in the field |

Order: empty scale → `t` → put a known weight on it → `c <grams>`. Tare and factor
are stored in flash (NVS) and survive a reboot. Use a weight in the range of a
spool (500–1000 g) and let the reading settle before calibrating.

Until a factor is set (`c`), the display shows `-- g` with `not calibrated - raw
<value>` below, and no `stable`/`cleared` events are printed: with the default
factor of 1 the "weight" would just be the raw HX711 reading (e.g. ~117800 on an
empty scale). The flash is erased on a full chip erase, so calibrate again after one.

### Stable weight

A spool counts once its weight stops moving: when the last 4 readings (2 s) vary
by at most 1.5 g and their average is at least 20 g, the firmware prints
`# scale: stable <grams> g` once. Lifting the spool (below 20 g) prints
`# scale: cleared`; the same spool settles again only after its weight changed by
3 g or more (pressed on, swapped without lifting). The display marks the weight
`SETTLING...` (orange) or `STABLE` (green) and shows the 2-second average while
steady, so the last digit does not flicker. This is the trigger for sending a
weight to the backend later.

### Auto-tare

Load cells drift a few grams with temperature and over time. While the scale is
empty, auto-tare moves the zero point back: when 10 readings in a row (5 s) all
lie within ±10 g of zero and vary by at most 2 g, their average becomes the new
zero, unless it is below 0.5 g. Serial prints `# auto-tare: corrected <n> g drift`.

- A spool (far above 10 g) never triggers it; a reading above the window starts
  the run over.
- Small items below 10 g left on the scale for 5 s are zeroed away.
- Only active after a calibration (`c`); the correction stays in RAM, so a
  reboot starts from the stored tare again. `t` still sets and stores the zero
  point by hand.

## Wi-Fi

The station connects to Wi-Fi with credentials set over serial; nothing is
built into the firmware:

```
w HomeNet my-passphrase
w "My Home Net" "pass phrase with spaces"
w CafeOpen                 # open network, no password
```

Arguments with spaces go in double quotes; inside quotes `\"` and `\\` stand for
`"` and `\`. The SSID has 1–32 bytes, the password 8–63 characters or 64 hex
digits (raw PSK). The firmware prints `# wifi: saved "<ssid>" (password set)`,
`# wifi: connecting to "<ssid>"` and then `# wifi: connected, ip …, rssi … dBm`
or `# wifi: not connected (<reason>)`, e.g. `NO_AP_FOUND` (wrong SSID, out of
range, 5 GHz only: the ESP32 uses 2.4 GHz) or `AUTH_FAIL` (wrong password).
It keeps retrying in the background.

The credentials are stored in NVS (namespace `wifi`, apart from the scale
settings; the Wi-Fi driver keeps no extra copy). They survive `pio run -t
upload` and reboots and are lost on a full flash erase. The password is never
printed. NVS is not encrypted: with physical access to the board the
credentials can be read out.

## Server

The station talks to the server's device API ([Devices](../../docs/devices.md))
in a task of its own, so a slow or missing server never stalls scale, NFC or
display.

```
u https://farm.example.org      # or u http://192.168.1.10:8000
```

The URL is the server root (a trailing `/` or `/api/v1` is removed). `https`
certificates are checked against the CA bundle built into ESP-IDF (public CAs
such as Let's Encrypt); self-signed certificates fail. Over plain `http` the
device token travels unencrypted, so use it only in your own LAN. The server
must be reachable from the station's network, not only on `localhost`.

1. Without a token the station asks the server for a pairing code, prints
   `# server: pairing code 123456 ...` and shows it on the display.
2. Enter the code under **Administration → Devices → Pair device**.
3. The station fetches its token (`# server: paired, token stored`) and sends
   a heartbeat every minute (firmware, signal, uptime, free RAM): `# server: online`.

With the first heartbeat after start or pairing, and whenever something
changes, the heartbeat carries the **inventory**: firmware and build time,
board, chip and revision, cores and clock, flash/PSRAM/heap size, MAC address,
Arduino core and ESP-IDF versions, last reset reason, NFC reader, display and
scale state (connected, calibrated). The server shows it under Devices →
Details.

When a tag arrives on the reader the station looks it up right away
(`POST /api/v1/nfc/device-scans`; the app opens its scan dialog and lists the
scan under Recent scans): `# server: tag <UID> = <name> - PLA, 742 g left` or `# server: tag
<UID> is not assigned`. The tag card then shows the spool or profile with a
dot in its colour, name, material and remaining weight, or **UNKNOWN TAG**
(assign it in the app's scan dialog). Without server, Wi-Fi or pairing it shows
the UID with the reason (`Not looked up: no Wi-Fi`). Umlauts are spelled out
(`ae`, `oe`, `ue`, `ss`); the built-in font has no other non-ASCII characters.

Codes expire after 10 minutes; the station then asks for a new one. When the
server is unreachable the station keeps working and retries after 2, 4, 8, …
up to 60 seconds (`# server: offline (no answer)` or `(HTTP <status>)`). A
rotated token arrives with a heartbeat and is stored right away (`# server:
new token stored`). If the server rejects the token (`401`, e.g. the device was
deleted) the station drops it and pairs again; a disabled device shows `device
disabled` and keeps asking every minute.

URL and token are stored in NVS (namespace `backend`) and survive uploads and
reboots; the token is never printed. `u unpair` drops it.

## Local page

Once Wi-Fi is connected the station listens on port 80
(`# api: listening on http://<ip>:80`):

- `http://<ip>/` shows the status (firmware, Wi-Fi, server, NFC, scale) to
  anyone in the LAN.
- `http://<ip>/settings` asks for the PIN, then changes Wi-Fi or the server
  URL, unpairs or restarts the station.

The PIN is set on the server when pairing or with **Set PIN** under
Administration → Devices ([Devices](../../docs/devices.md#local-page)). The
station stores only its PBKDF2 hash (NVS namespace `localpin`, `# page: PIN
set`); unpairing removes it. Sessions live in RAM and end after 15 idle
minutes or a restart; 5 wrong PINs lock the login for 1 minute, doubling up to
15 minutes (`# page: wrong PIN`).

The same server answers signed requests from the server (`/api/v1/…`, see
[Server requests to the device](../../docs/devices.md#server-requests-to-the-device)).
The command key arrives with a heartbeat (`# server: command key stored`) and
is kept in NVS next to the token; the server time from each heartbeat is the
clock for the 30-second window. Rejected requests print `# api: … rejected
(<reason>)`. The station reports its IP and port in the inventory, and sends
a heartbeat right away when they change (e.g. after connecting).

## Libraries

| Library | License |
|---|---|
| `bogde/HX711` 0.7.5 | MIT |
| `adafruit/Adafruit PN532` 1.3.4 | BSD (keep the copyright notice in binary distributions) |
| `adafruit/Adafruit BusIO` 1.17 (dependency) | MIT |
| `adafruit/Adafruit GFX Library` 1.13 | BSD |
| `adafruit/Adafruit ST7735 and ST7789 Library` 1.12 | MIT |
| `bblanchon/ArduinoJson` 7.4 | MIT |

Check the license of every new library before adding it (the repository is MIT).
