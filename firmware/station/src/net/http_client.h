// HTTP(S) requests to the server, shared by the backend task and the OTA
// download. https:// is checked against the CA bundle built into ESP-IDF
// (public CAs such as Let's Encrypt; self-signed certificates fail). With a
// device token the request carries `Authorization: Device <token>`.
#pragma once

#include <HTTPClient.h>
#include <NetworkClientSecure.h>
#include <WiFi.h>

#include <cstddef>
#include <cstdint>

namespace http {

constexpr size_t kMaxResponseBytes = 2048;

// One request; keep it alive while reading the answer (stream()).
class Request {
 public:
  // False if the URL cannot be used. `token` may be null or "".
  bool begin(const char* url, const char* token, uint32_t connect_timeout_ms,
             uint32_t read_timeout_ms);
  HTTPClient& client() { return http_; }
  ~Request() { http_.end(); }

 private:
  WiFiClient plain_;
  NetworkClientSecure secure_;
  HTTPClient http_;
};

struct Response {
  int status = 0;  // HTTP status, or < 0 for a connection error
  char body[kMaxResponseBytes + 1] = "";
  size_t length = 0;  // cut at kMaxResponseBytes
};

// POST a JSON body and read the (short) answer. Blocks the calling task.
void post_json(const char* url, const char* body, const char* token, Response& out);

// post_json() to <base>/api/v1<path>, e.g. ("http://10.0.0.5:8000",
// "/devices/heartbeat").
void post_api(const char* base, const char* path, const char* body, const char* token,
              Response& out);

// "HTTP 500" or "no answer", for logs and the display.
void describe_failure(const Response& response, char* out, size_t out_size);

}  // namespace http
