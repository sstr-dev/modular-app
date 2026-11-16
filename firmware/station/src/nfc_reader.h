// NFC reader of the station. The reader is chosen at build time
// (`STATION_NFC_PN532`, later `STATION_NFC_PN5180`); without one, all
// functions report "no reader".
#pragma once

#include "nfc_core.h"

namespace nfc {

// Starts the reader; false if none is configured or it does not answer.
bool begin();

// Reader name and firmware for the boot log, e.g. "PN532 v1.6".
const char* reader_info();

// One poll for a tag in the field; fills `uid` and returns true if one
// answered. Returns within about 100 ms when no tag is present.
bool poll(Uid& uid);

}  // namespace nfc
