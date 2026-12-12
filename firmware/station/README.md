# Spool station firmware

ESP32 firmware for the spool station: scale (HX711 + load cell), NFC tag
detection (PN532 for now; PN5180 for ISO 15693 tags follows) and an ST7789
display, connected to the server over Wi-Fi (pairing and heartbeat, see
[Devices](../../docs/guide/devices.md)). Built with
[PlatformIO](https://platformio.org/); the Arduino framework keeps sketches from
the Arduino IDE portable.

Current state (firmware 0.7.0): scale with calibration, stable-weight detection
and auto-tare; PN532 tag detection with lookup on the server; NTAG reading and
writing on request of the server; display; pairing, heartbeat and inventory;
local status/settings page; firmware updates over the air. Not yet: sending a
weight to the server (weighing a spool), buttons, the PN5180.

## Layout

`src/main.cpp` only wires the parts together; each folder has one concern.
Includes name the folder (`#include "net/backend.h"`).

| Path | Content |
|---|---|
| `platformio.ini` | Environments `esp32s3`, `esp32` (devices) and `native` (tests on the PC), board selection, libraries |
| `src/board.h`, `src/boards/*.h` | Pins and parts per board (scale, NFC reader, display), chosen with `-D STATION_BOARD_<NAME>` |
| `src/main.cpp` | `setup()`/`loop()`: starts the parts and polls them |
| **`src/hw/`** | **Hardware** |
| `hw/scale_device.*` | HX711 readings, calibration, auto-tare, settle detection (commands `t`, `c`, `a`, `s`) |
| `hw/nfc_reader.h`, `hw/nfc_pn532.cpp`, `hw/nfc_none.cpp` | NFC reader driver, one per reader (`STATION_NFC_PN532`); `nfc_none.cpp` without reader |
| `hw/tag_watch.*` | Tag arrived/removed on the reader |
| `hw/display.h` | Display interface (`STATION_DISPLAY_ST7789`; `hw/display/none.cpp` without display) |
| `hw/display/st7789.cpp`, `hw/display/st7789_ui.h` | ST7789 panel: SPI, backlight, power, text helpers shared by the areas |
| `hw/display/areas.cpp`, `hw/display/tag_card.cpp` | Status pills, weight card, footer; tag card (update, pairing code, spool/profile, unknown tag) |
| **`src/net/`** | **Network** |
| `net/wifi.*` | Wi-Fi connection with the stored credentials (command `w`) |
| `net/backend.*` | Server connection in its own task: token, command key, a small job queue (firmware update, tag lookup, heartbeat; command `u`) |
| `net/pairing.*` | Pairing without token: request the code, poll until it was entered, hand over token and PIN |
| `net/http_client.*` | HTTP(S) requests with timeouts, TLS and the device token, shared by backend and OTA |
| `net/ota.*` | Firmware update over the air: download, SHA-256 check, flash the inactive OTA slot |
| **`src/web/`** | **Local HTTP server (port 80, loop task)** |
| `web/server.*`, `web/routes.h` | Server start, signed API routes (signature check before, signed answer after), delayed restart/Wi-Fi change |
| `web/page_routes.cpp` | Status page and PIN-protected settings (routes marked as needing a session) |
| `web/api_routes.cpp` | Signed server requests: `nfc/read`, `nfc/write`, `pin`, `ota` |
| `web/local_pin.*` | PBKDF2 hash of the settings PIN |
| **`src/app/`** | **Station logic** |
| `app/ui.*` | What the display shows, dimming and wake-up (command `d`) |
| `app/inventory.*` | Hardware/software details sent with the heartbeat |
| `app/status_page.*` | Rows of the local status page |
| `app/serial_commands.*` | Serial commands (list in the header) |
| `src/store/settings.*` | Everything kept in NVS: namespaces and keys at one place |
| `src/version.*` | Firmware version and the marker the server reads from uploaded images |
| **`lib/`** | **Hardware-free logic, shared with the native tests** |
| `lib/scale_core/` | Median, calibration, auto-tare, stable weight |
| `lib/nfc_core/` | UID format, tag arrived/removed, NFC Forum Type 2 (NTAG) reading, writing (changed pages only, read back, data area only) and NDEF length |
| `lib/screen_core/` | Display power logic (dim/off after inactivity) |
| `lib/wifi_core/` | Parsing and checking `w` arguments |
| `lib/backend_core/` | URL check, device API JSON, retry delays |
| `lib/api_core/` | Signed requests (signature text, clock, replay protection), tag read answer, OTA request |
| `lib/page_core/` | Local page (HTML, PIN lockout, sessions, cookies) |
| `test/test_native_*/` | Unity tests run on the PC (`pio test -e native`) |
| `test/test_esp32_*/` | Unity tests run on the device (`pio test -e esp32s3`), none yet |

A new board: copy a file in `src/boards/`, add it to `src/board.h` and add an
environment with its `-D STATION_BOARD_<NAME>`. A new server request: a
handler in `web/api_routes.cpp` registered with `api_route()`; the signature
is handled there. A new job for the server task: an entry in `Job`
(`net/backend.cpp`) and its case in `step()`.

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

## Build and flash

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

## Serial commands

Send with a newline (115200 baud). The list is printed at boot and for any unknown command.

| Command | Effect |
|---|---|
| `t` | Tare: empty scale becomes the zero point |
| `c <grams>` | Calibrate with a known weight on the scale, e.g. `c 500` |
| `p` | Print offset, factor and display timeout |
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
| `n raw` | NFC diagnostics: one raw poll with ACK and response timing |
| `n reset` | Set the NFC reader up again (bus clear, SAM configuration) |

Tare, calibration, auto-tare, display timeout, Wi-Fi and server settings are
stored in NVS (`src/store/settings.*`).

## Boards

| Environment | Board | Notes |
|---|---|---|
| `esp32s3` (default) | ESP32-S3-DevKitC-1 N16R8: 16 MB flash, 8 MB octal PSRAM | Flash over the USB-C port labelled COM/UART. Not usable: GPIO 26–32 (flash), 35–37 (PSRAM), 19/20 (native USB), 43/44 (UART0); strapping pins 0, 3, 45, 46 |
| `esp32` | ESP32-WROOM-32 (4 MB flash, no PSRAM) | Scale only (no NFC reader, no display configured). Strapping pins 0, 2, 5, 12, 15; GPIO 6–11 flash; 34–39 input only |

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
when loaded, swap A+ and A-. Pins are set per board in `src/boards/*.h`.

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
(the PN532 answers at I2C address 0x24 only with the right order). An ESP reset
(reset button, USB flashing) does not reset the PN532; cut off in the middle of
a transfer it can block the bus. The firmware clears the bus before starting
the reader (`# nfc: I2C bus blocked - clearing it`) and tries again every 10 s
(`# nfc: PN532 v1.6 found`); if it never comes back, unplug the power.

**A tag is found once, then "removed" while it still lies on the reader:**
the PN532 resets itself when it powers the tag (its supply sags) and forgets
its setup; polls then never finish. The firmware notices the silent poll and
sets the reader up again (`# nfc: reader reset itself - set up again (… n
times; check its power supply)`, count also as "Reader resets" on the local
status page and `nfc_resets` in the inventory), so tags keep working, but the
supply should be fixed: short, soldered VCC/GND wires (no loose jumpers), a
capacitor of 100–470 µF plus 100 nF directly at the PN532's VCC/GND, or a
separate 3.3 V supply. Many red V3 boards also accept 5 V on VCC through their
own regulator; check the board first, and that the I2C pull-ups do not then pull
SDA/SCL to 5 V (the ESP32 is not 5 V tolerant). Diagnostics: `n raw` sends one
raw poll (`resp -1 ms`: the reader lost its setup), `n reset` sets it up again. Serial output goes to the COM/UART port; on the native USB port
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

Tare and calibrate with the [serial commands](#serial-commands) `t` and `c`.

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

The station talks to the server's device API ([Devices](../../docs/guide/devices.md))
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
the UID with the reason (`Not looked up: no Wi-Fi`). The station never assigns
a spool to a printer by itself. Umlauts are spelled out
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
Administration → Devices ([Devices](../../docs/guide/devices.md#local-page)). The
station stores only its PBKDF2 hash (NVS namespace `localpin`, `# page: PIN
set`); unpairing removes it. Sessions live in RAM and end after 15 idle
minutes or a restart; 5 wrong PINs lock the login for 1 minute, doubling up to
15 minutes (`# page: wrong PIN`).

The same server answers signed requests from the server (`/api/v1/nfc/read`,
`/api/v1/nfc/write`, `/api/v1/pin`, `/api/v1/ota`; see
[Server requests to the device](../../docs/guide/devices.md#server-requests-to-the-device)).
Reading and writing cover NTAG213/215/216 (only changed pages of the NDEF data
area are written, each read back; CC, lock and configuration pages are never
touched); MIFARE Classic tags are reported by UID only.
The command key arrives with a heartbeat (`# server: command key stored`) and
is kept in NVS next to the token; the server time from each heartbeat is the
clock for the 30-second window. Rejected requests print `# api: … rejected
(<reason>)`. The station reports its IP and port in the inventory, and sends
a heartbeat right away when they change (e.g. after connecting).

## Firmware updates

After one USB flash of 0.6.0 or newer, updates come from the server
([Firmware updates](../../docs/guide/devices.md#firmware-updates)). Bump
`STATION_FIRMWARE_VERSION` in `src/version.h` first: the server marks an
update done when the heartbeat reports the new version, and it rejects a
version that is already uploaded with other content.

CI builds both boards on every push to `main` that touches `firmware/` and keeps
the images as the generic package `station-firmware` (version
`STATION_FIRMWARE_VERSION` without `station `, files `station-esp32s3.bin` and
`station-esp32.bin`) in the Forgejo package registry; an existing version is not
replaced. With the Forgejo integration set up, the server imports it under
Administration → Devices → Firmware → **From registry**; otherwise download one
there and upload it as below, or build and upload locally.

From the command line (or the VS Code tasks "Firmware: upload to server …"):

```sh
pio run -e esp32s3 -t upload_server                       # build + upload
STATION_UPDATE=all pio run -e esp32s3 -t upload_server    # + update online stations
python scripts/upload_server.py .pio/build/esp32s3/firmware.bin --update "Station 1"
```

`scripts/upload_server.py` reads its settings from the environment or from
`.env.server` next to `platformio.ini` (ignored by git):

```sh
STATION_SERVER_URL=http://localhost:8000
STATION_API_KEY=ak_...        # API key of a superuser, read-write
# STATION_UPDATE=all          # or device names/ids, comma separated
# STATION_UPDATE_WAIT=600     # seconds to wait for done/failed, 0: do not wait
```

It uploads `firmware.bin` (an identical image uploaded before is reused),
sends the update to the chosen stations (`all`: every online station with a
matching chip that runs another version), waits until each reports the new
version or a failure, and exits non-zero if one fails. In the browser, upload
under Administration → Devices → **Firmware** and choose **Update firmware**
in the station's actions.

The station accepts the signed `POST /api/v1/ota` (`# api: firmware update to
… requested`), downloads in the server task (`# ota: downloading …`, progress
every 25 %) and shows "UPDATING FIRMWARE" with the percentage on the display.
On success it prints `# ota: … installed` and restarts; on failure (`# ota:
failed (<reason>)`) the running firmware stays and the reason goes to the
server with the next heartbeat. The inventory shows the running slot
(`app_slot`: `app0`/`app1`). Both boards use partition tables with two OTA
slots (`default_16MB.csv`: 6.25 MB each; `esp32dev` default: 1.25 MB each,
the 0.7.0 image fills ~92 % of it). There is no automatic rollback when a new
image crashes after start (the Arduino core marks it valid at boot); flash
over USB in that case.

## Libraries

| Library | License |
|---|---|
| `bogde/HX711` 0.7.5 | MIT |
| `adafruit/Adafruit PN532` 1.3.4 | BSD (keep the copyright notice in binary distributions) |
| `adafruit/Adafruit BusIO` 1.17 (dependency) | MIT |
| `adafruit/Adafruit GFX Library` 1.13 | BSD |
| `adafruit/Adafruit ST7735 and ST7789 Library` 1.12 | MIT |
| `adafruit/Adafruit seesaw Library` 1.7 (dependency of the ST7789 library, not used) | BSD |
| `bblanchon/ArduinoJson` 7.4 | MIT |

Check the license of every new library before adding it (the repository is MIT).
