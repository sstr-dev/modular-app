#include "version.h"

#ifndef ARDUINO_BOARD
#define ARDUINO_BOARD ""
#endif

extern const char kFirmwareMarker[] =
    "STATION-FIRMWARE;version=" STATION_FIRMWARE_VERSION ";board=" ARDUINO_BOARD ";";
