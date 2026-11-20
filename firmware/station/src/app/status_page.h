// Rows of the local status page (web/page_routes.cpp): station, Wi-Fi,
// server, NFC and scale.
#pragma once

#include <cstddef>

#include "page_core.h"

namespace status_page {

// Fills up to `max` rows; the texts stay valid until the next call (loop
// task only). Returns how many.
size_t rows(page::Row* out, size_t max);

}  // namespace status_page
