#include "net/ota.h"

#include <Arduino.h>
#include <Update.h>
#include <esp_ota_ops.h>
#include <mbedtls/sha256.h>

#include <cstdio>
#include <cstring>

#include "backend_core.h"
#include "net/http_client.h"

namespace ota {
namespace {

constexpr uint32_t kConnectTimeoutMs = 5000;
constexpr uint32_t kReadTimeoutMs = 15000;
// Let lower-priority tasks (idle, watchdog) run while flashing.
constexpr size_t kYieldEveryBytes = 16 * 1024;

// Receives the HTTP body (HTTPClient decodes chunked transfers): hashes it
// and writes it to the OTA slot.
class Sink : public Stream {
 public:
  Sink(uint32_t total, Progress progress) : total_(total), progress_(progress) {
    mbedtls_sha256_init(&sha_);
    mbedtls_sha256_starts(&sha_, 0);
  }
  ~Sink() override { mbedtls_sha256_free(&sha_); }

  size_t write(uint8_t byte) override { return write(&byte, 1); }
  size_t write(const uint8_t* data, size_t size) override {
    if (failed_ || written_ + size > total_) {
      failed_ = true;  // more data than announced
      return 0;
    }
    if (Update.write(const_cast<uint8_t*>(data), size) != size) {
      failed_ = true;
      return 0;
    }
    mbedtls_sha256_update(&sha_, data, size);
    written_ += size;
    const uint8_t now = api::percent(written_, total_);
    if (now != shown_ && progress_ != nullptr) {
      shown_ = now;
      progress_(now);
    }
    if (written_ - yielded_ >= kYieldEveryBytes) {
      yielded_ = written_;
      vTaskDelay(1);
    }
    return size;
  }
  int available() override { return 0; }
  int read() override { return -1; }
  int peek() override { return -1; }
  void flush() override {}

  uint32_t written() const { return written_; }
  bool failed() const { return failed_; }
  void digest_hex(char* out) {
    uint8_t digest[32];
    mbedtls_sha256_finish(&sha_, digest);
    api::to_hex(digest, sizeof(digest), out);
  }

 private:
  mbedtls_sha256_context sha_;
  uint32_t total_;
  Progress progress_;
  uint32_t written_ = 0;
  uint32_t yielded_ = 0;
  uint8_t shown_ = 255;
  bool failed_ = false;
};

bool fail(char* error, size_t error_size, const char* format, const char* detail = "") {
  std::snprintf(error, error_size, format, detail);
  Serial.printf("# ota: failed (%s)\n", error);
  return false;
}

}  // namespace

bool fits(const api::OtaRequest& request, const char** error) {
  const esp_partition_t* slot = esp_ota_get_next_update_partition(nullptr);
  if (slot == nullptr) {
    *error = "No OTA partition";
    return false;
  }
  if (request.size > slot->size) {
    *error = "Image too large for the OTA slot";
    return false;
  }
  return true;
}

bool install(const char* base_url, const char* token, const api::OtaRequest& request,
             Progress progress, char* error, size_t error_size) {
  const char* why = "";
  if (!fits(request, &why)) {
    return fail(error, error_size, "%s", why);
  }
  char url[backend::kMaxUrlBytes + api::kMaxOtaPathBytes + 16];
  std::snprintf(url, sizeof(url), "%s%s%s", base_url, backend::kApiPrefix, request.path);
  Serial.printf("# ota: downloading %s (%lu bytes)\n", request.version,
                static_cast<unsigned long>(request.size));

  http::Request download;
  if (!download.begin(url, token, kConnectTimeoutMs, kReadTimeoutMs)) {
    return fail(error, error_size, "Bad server URL");
  }
  HTTPClient& http = download.client();
  const int status = http.GET();
  if (status != 200) {
    if (status > 0) {
      char text[12];
      std::snprintf(text, sizeof(text), "%d", status);
      return fail(error, error_size, "Download: HTTP %s", text);
    }
    return fail(error, error_size, "Download: no answer");
  }
  const int announced = http.getSize();  // -1 for chunked transfers
  if (announced >= 0 && static_cast<uint32_t>(announced) != request.size) {
    return fail(error, error_size, "Download has the wrong size");
  }
  if (!Update.begin(request.size, U_FLASH)) {
    return fail(error, error_size, "Flash: %s", Update.errorString());
  }
  Sink sink(request.size, progress);
  const int received = http.writeToStream(&sink);
  if (received < 0 || sink.failed() || sink.written() != request.size) {
    Update.abort();
    if (received < 0) {
      return fail(error, error_size, "Download: %s", HTTPClient::errorToString(received).c_str());
    }
    return fail(error, error_size, sink.failed() ? "Flash: write failed" : "Download incomplete");
  }
  char digest[65];
  sink.digest_hex(digest);
  if (std::strcmp(digest, request.sha256) != 0) {
    Update.abort();
    return fail(error, error_size, "SHA-256 mismatch");
  }
  // Checks the image (magic, chip, checksum) and makes it the boot image.
  if (!Update.end()) {
    return fail(error, error_size, "Image rejected: %s", Update.errorString());
  }
  Serial.printf("# ota: %s installed\n", request.version);
  return true;
}

}  // namespace ota
