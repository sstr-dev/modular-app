// Serial commands (115200 baud, send with newline):
//   t            tare: empty scale -> new zero point
//   c <grams>    calibrate with a known weight on the scale, e.g. "c 500"
//   p            print the calibration and the display timeout
//   s            serial scale output on/off (e.g. to watch NFC events only)
//   a            auto-tare on/off (zero tracking while the scale is empty)
//   d <seconds>  display timeout: dim after half, off after the full time,
//                0 = always on (default 60); a tag, a weight change, a scale
//                status change or a serial command wake it
//   n            NFC check: does the reader answer, is a tag in the field
//   n raw        NFC diagnostics: one raw poll, ACK and response timed
//   n reset      set the NFC reader up again (bus clear, SAM configuration)
//   w            Wi-Fi status
//   w <ssid> [<password>]  store Wi-Fi credentials and connect; quote an
//                argument with spaces ("My Net"), no password = open network
//   w -          remove the stored Wi-Fi credentials
//   u            server status
//   u <url>      server URL, e.g. "u https://farm.example.org" or
//                "u http://192.168.1.10:8000" (https: public CA certificates)
//   u -          remove the server URL
//   u unpair     forget the device token and pair again
// Tare, calibration, auto-tare, display timeout, Wi-Fi and server settings
// are stored in NVS (store/settings.h); the Wi-Fi password is never printed.
#pragma once

namespace serial_commands {

// Prints the command overview.
void print_help();

// Reads serial input and runs complete lines; call from loop().
void poll();

}  // namespace serial_commands
