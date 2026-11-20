// Firmware version, sent to the server with every heartbeat.
#pragma once

#define STATION_FIRMWARE_VERSION "station 0.7.0"

// "STATION-FIRMWARE;version=<version>;board=<ARDUINO_BOARD>;" in the image:
// the server reads version and board from an uploaded firmware.bin
// (backend/app/modules/devices/firmware.py). Printed at boot, which also
// keeps the linker from dropping it.
extern const char kFirmwareMarker[];
