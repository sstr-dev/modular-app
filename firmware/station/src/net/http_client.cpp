#include "net/http_client.h"

#include <cstdio>
#include <cstring>

#include "backend_core.h"

namespace http {
namespace {

constexpr uint32_t kConnectTimeoutMs = 4000;
constexpr uint32_t kResponseTimeoutMs = 6000;

}  // namespace

bool Request::begin(const char* url, const char* token, uint32_t connect_timeout_ms,
                    uint32_t read_timeout_ms) {
  const bool tls = backend::is_https(url);
  if (tls) {
    secure_.useBuiltinCACertBundle();
  }
  NetworkClient& client = tls ? static_cast<NetworkClient&>(secure_) : plain_;
  http_.setConnectTimeout(connect_timeout_ms);
  http_.setTimeout(read_timeout_ms);
  if (!http_.begin(client, url)) {
    return false;
  }
  if (token != nullptr && token[0] != '\0') {
    char header[backend::kMaxTokenBytes + 8];
    std::snprintf(header, sizeof(header), "Device %s", token);
    http_.addHeader("Authorization", header);
  }
  return true;
}

void post_json(const char* url, const char* body, const char* token, Response& out) {
  out = Response{};
  Request request;
  if (!request.begin(url, token, kConnectTimeoutMs, kResponseTimeoutMs)) {
    out.status = -1;
    return;
  }
  HTTPClient& http = request.client();
  http.addHeader("Content-Type", "application/json");
  out.status = http.POST(String(body));
  if (out.status > 0) {
    const String text = http.getString();
    out.length = text.length() < kMaxResponseBytes ? text.length() : kMaxResponseBytes;
    std::memcpy(out.body, text.c_str(), out.length);
    out.body[out.length] = '\0';
  }
}

void post_api(const char* base, const char* path, const char* body, const char* token,
              Response& out) {
  char url[backend::kMaxUrlBytes + 96];
  std::snprintf(url, sizeof(url), "%s%s%s", base, backend::kApiPrefix, path);
  post_json(url, body, token, out);
}

void describe_failure(const Response& response, char* out, size_t out_size) {
  if (response.status > 0) {
    std::snprintf(out, out_size, "HTTP %d", response.status);
  } else {
    std::snprintf(out, out_size, "no answer");
  }
}

}  // namespace http
