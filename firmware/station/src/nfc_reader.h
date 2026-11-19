// NFC reader of the station. The reader is chosen at build time
// (`STATION_NFC_PN532`, later `STATION_NFC_PN5180`); without one, all
// functions report "no reader".
#pragma once

#include <cstddef>
#include <cstdint>

#include "nfc_core.h"

namespace nfc {

// Starts the reader; false if none is configured or it does not answer.
bool begin();

// Reader name and firmware for the boot log, e.g. "PN532 v1.6".
const char* reader_info();

// One poll for a tag in the field; fills `uid` and returns true if one
// answered. Returns within about 100 ms when no tag is present.
bool poll(Uid& uid);

// Troubleshooting (serial command `n`): whether the reader answers and a tag
// is in the field, as one line.
void check(char* out, size_t out_size);

constexpr size_t kMaxTagBytes = 231 * 4;  // NTAG216: pages 0-230

struct TagMemory {
  Uid uid;
  char tag_type[24] = "";  // "NTAG215", "MIFARE Classic", ...
  bool type2 = false;      // NTAG / Ultralight (NFC Forum Type 2 layout)
  size_t length = 0;       // bytes read from page 0; 0 = only the UID
  uint8_t bytes[kMaxTagBytes] = {};
};

// Reads the tag on the reader, trying for up to `wait_ms`: NTAG memory from
// page 0 to the end of the NDEF message, other tags only by UID. Call from the
// same task as poll(). On failure `error` says why; a reader that stopped
// answering is started again.
bool read_tag(TagMemory& out, uint32_t wait_ms, const char** error);

}  // namespace nfc
