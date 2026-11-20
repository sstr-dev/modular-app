// Watches the NFC reader for tags: "# nfc: tag <UID> (<n> bytes)" when one
// arrives, "# nfc: removed" when it is gone (UID as upper-case hex, the
// format the server stores). A tag lying on the reader is reported once.
#pragma once

#include "hw/nfc_reader.h"

namespace tag_watch {

// Starts the reader; false if there is none or it does not answer (poll()
// then tries again every 10 s).
bool begin();
bool ready();

// One poll; tells whether a tag arrived or left.
nfc::TagPresence::Event poll();

bool present();
const char* uid();  // "" when no tag is present

}  // namespace tag_watch
