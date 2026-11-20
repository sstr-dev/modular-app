// NFC reader of the station. The reader is chosen at build time
// (`STATION_NFC_PN532`, later `STATION_NFC_PN5180`); without one, all
// functions report "no reader".
#pragma once

#include <cstddef>
#include <cstdint>

#include "board.h"
#include "nfc_core.h"

namespace nfc {

#if defined(STATION_NFC_PN532)
constexpr bool kReaderConfigured = true;
#else
constexpr bool kReaderConfigured = false;
#endif

// Starts the reader, trying `attempts` times (with an I2C bus clear each);
// false if none is configured or it does not answer.
bool begin(int attempts = 3);

// Reader name and firmware for the boot log, e.g. "PN532 v1.6".
const char* reader_info();

// How often the reader reset itself and was set up again since boot (a
// growing number points to its power supply).
uint32_t recovery_count();

// One poll for a tag in the field; fills `uid` and returns true if one
// answered. Returns within about 100 ms when no tag is present. A reader that
// reset itself (no answer to a poll) is set up again, at most once a second.
bool poll(Uid& uid);

// Troubleshooting (serial command `n`): whether the reader answers and a tag
// is in the field, as one line.
void check(char* out, size_t out_size);
// Diagnostics (`n raw`): one InListPassiveTarget with ACK and response
// timed separately ("resp -1 ms": the reader lost its setup).
void check_raw(char* out, size_t out_size);

// Reads the tag on the reader, trying for up to `wait_ms`: NTAG memory from
// page 0 to the end of the NDEF message, other tags only by UID. Call from the
// same task as poll(). On failure `error` says why; a reader that stopped
// answering is started again.
bool read_tag(TagMemory& out, uint32_t wait_ms, const char** error);

constexpr size_t kMaxWrittenPages = kMaxTagBytes / kPageBytes;

// Writes `data` (whole pages) from `start_page` on the NTAG on the reader,
// trying for up to `wait_ms`; only into the NDEF data area, only pages that
// differ, each read back (nfc_core.h write_type2). `expect_uid` ("" = any)
// must match the tag. `uid` gets the tag's UID, `written` the page numbers.
// On failure `error` says why. Call from the same task as poll().
bool write_tag(const char* expect_uid, size_t start_page, const uint8_t* data, size_t length,
               uint32_t wait_ms, char* uid, size_t uid_size, uint16_t* written,
               size_t& written_count, const char** error);

}  // namespace nfc
