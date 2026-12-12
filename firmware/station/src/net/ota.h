// Firmware update over the air (docs/guide/devices.md "Firmware updates").
//
// The server sends a signed POST /api/v1/ota (web/api_routes.cpp) naming an image;
// the backend task downloads it from <server>/api/v1<path> with the device
// token and writes it into the inactive OTA slot while hashing it. Only when
// size and SHA-256 match the request and ESP-IDF accepted the image (chip,
// checksum) does the next boot start it; otherwise the running firmware stays.
#pragma once

#include <cstddef>
#include <cstdint>

#include "api_core.h"

namespace ota {

// Whether the request can be tried at all (an OTA slot exists and is large
// enough); `error` says why not.
bool fits(const api::OtaRequest& request, const char** error);

// Called with the progress in percent (only when it changes).
using Progress = void (*)(uint8_t percent);

// Downloads and flashes the image; blocks the calling task for the whole
// download. True when the new image will start with the next boot; false
// with a short reason in `error` otherwise (the old image stays active).
bool install(const char* base_url, const char* token, const api::OtaRequest& request,
             Progress progress, char* error, size_t error_size);

}  // namespace ota
