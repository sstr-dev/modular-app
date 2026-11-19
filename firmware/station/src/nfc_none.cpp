// Build without an NFC reader (no STATION_NFC_* flag set).
#if !defined(STATION_NFC_PN532)

#include <cstdio>

#include "nfc_reader.h"

namespace nfc {

bool begin() { return false; }

const char* reader_info() { return "none configured"; }

bool poll(Uid&) { return false; }

void check(char* out, size_t out_size) { std::snprintf(out, out_size, "no reader configured"); }

bool read_tag(TagMemory&, uint32_t, const char** error) {
  *error = "No NFC reader";
  return false;
}

}  // namespace nfc

#endif
