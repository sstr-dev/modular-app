// Build without an NFC reader (no STATION_NFC_* flag set).
#include "board.h"

#if !defined(STATION_NFC_PN532)

#include <cstdio>

#include "hw/nfc_reader.h"

namespace nfc {

bool begin(int) { return false; }

const char* reader_info() { return "none configured"; }

uint32_t recovery_count() { return 0; }

bool poll(Uid&) { return false; }

void check(char* out, size_t out_size) { std::snprintf(out, out_size, "no reader configured"); }

void check_raw(char* out, size_t out_size) { std::snprintf(out, out_size, "no reader configured"); }

bool read_tag(TagMemory&, uint32_t, const char** error) {
  *error = "No NFC reader";
  return false;
}

bool write_tag(const char*, size_t, const uint8_t*, size_t, uint32_t, char*, size_t, uint16_t*,
               size_t& written_count, const char** error) {
  written_count = 0;
  *error = "No NFC reader";
  return false;
}

}  // namespace nfc

#endif
