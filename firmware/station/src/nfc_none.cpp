// Build without an NFC reader (no STATION_NFC_* flag set).
#if !defined(STATION_NFC_PN532)

#include "nfc_reader.h"

namespace nfc {

bool begin() { return false; }

const char* reader_info() { return "none configured"; }

bool poll(Uid&) { return false; }

}  // namespace nfc

#endif
