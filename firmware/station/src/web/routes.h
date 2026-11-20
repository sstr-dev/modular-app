// Shared by server.cpp, page_routes.cpp and api_routes.cpp (not for other
// modules).
#pragma once

#include <WebServer.h>

#include <cstddef>

#include "web/server.h"
#include "wifi_core.h"

namespace web {

WebServer& server();

// A signed server request: `body` is the verified request body; write the
// JSON answer into `answer` and return the HTTP status. Signature, clock
// window and nonce are checked before, the answer is signed after.
using ApiHandler = int (*)(const String& body, char* answer, size_t answer_size);
void api_route(const char* path, ApiHandler handler);
// Writes {"error": message} and returns `status`, for API handlers.
int api_error(int status, const char* message, char* answer, size_t answer_size);

void add_page_routes(StatusRows status_rows);
void add_api_routes();

// Actions that cut the connection run shortly after the answer was sent.
void restart_later();
void connect_wifi_later(const wifi::Credentials& credentials);

}  // namespace web
