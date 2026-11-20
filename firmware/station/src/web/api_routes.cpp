// Signed requests from the server (see server.h):
//   POST /api/v1/nfc/read  tag on the reader: UID, type, NTAG memory (hex)
//   POST /api/v1/nfc/write write NTAG pages: {"data", "start_block", "expect_uid"}
//                          -> {"uid", "written_blocks"} (same as agents)
//   POST /api/v1/pin       new PIN hash for the settings page
//   POST /api/v1/ota       install a firmware image from the server (net/ota.h)
#include <Arduino.h>

#include <cstdio>
#include <cstring>

#include "api_core.h"
#include "backend_core.h"
#include "hw/nfc_reader.h"
#include "net/backend.h"
#include "net/ota.h"
#include "web/local_pin.h"
#include "web/routes.h"

namespace web {
namespace {

constexpr uint32_t kReadWaitMs = 2000;
constexpr uint32_t kWriteWaitMs = 4000;
constexpr char kOk[] = "{\"ok\":true}";

int ok(char* answer, size_t answer_size) {
  std::snprintf(answer, answer_size, "%s", kOk);
  return 200;
}

int nfc_read(const String&, char* answer, size_t answer_size) {
  if (backend::updating()) {
    return api_error(409, "A firmware update is running", answer, answer_size);
  }
  static nfc::TagMemory tag;  // ~1 KB, loop task only
  const char* error = "";
  if (!nfc::read_tag(tag, kReadWaitMs, &error)) {
    Serial.printf("# api: nfc read failed (%s)\n", error);
    return api_error(409, error, answer, answer_size);
  }
  char uid[nfc::kUidTextSize];
  nfc::format_uid(tag.uid, uid, sizeof(uid));
  api::TagRead read;
  read.uid = uid;
  read.tag_type = tag.tag_type;
  read.type2 = tag.type2;
  read.memory = tag.bytes;
  read.length = tag.length;
  read.reader = nfc::reader_info();
  if (!api::build_read_answer(read, answer, answer_size)) {
    return api_error(500, "Answer too large", answer, answer_size);
  }
  Serial.printf("# api: nfc read %s (%s, %u bytes)\n", uid, tag.tag_type,
                static_cast<unsigned>(tag.length));
  return 200;
}

int nfc_write(const String& body, char* answer, size_t answer_size) {
  if (backend::updating()) {
    return api_error(409, "A firmware update is running", answer, answer_size);
  }
  static api::WriteRequest request;  // ~1 KB, loop task only
  if (!api::parse_write_request(body.c_str(), body.length(), request)) {
    return api_error(422, "Invalid write request", answer, answer_size);
  }
  static uint16_t written[nfc::kMaxWrittenPages];
  size_t count = 0;
  char uid[nfc::kUidTextSize];
  const char* error = "";
  if (!nfc::write_tag(request.expect_uid, request.start_page, request.data, request.length,
                      kWriteWaitMs, uid, sizeof(uid), written, count, &error)) {
    Serial.printf("# api: nfc write failed (%s)\n", error);
    return api_error(409, error, answer, answer_size);
  }
  if (!api::build_write_answer(uid, written, count, answer, answer_size)) {
    return api_error(500, "Answer too large", answer, answer_size);
  }
  Serial.printf("# api: nfc write %s (%u pages changed)\n", uid, static_cast<unsigned>(count));
  return 200;
}

int set_pin(const String& body, char* answer, size_t answer_size) {
  backend::PinHash pin;
  if (!backend::parse_pin_hash(body.c_str(), body.length(), pin)) {
    return api_error(422, "Invalid PIN hash", answer, answer_size);
  }
  if (!local_pin::set(pin)) {
    return api_error(500, "Could not store the PIN", answer, answer_size);
  }
  return ok(answer, answer_size);
}

// Accepted right away (202); the backend task downloads and flashes the
// image, then restarts.
int start_update(const String& body, char* answer, size_t answer_size) {
  api::OtaRequest request;
  if (!api::parse_ota_request(body.c_str(), body.length(), request)) {
    return api_error(422, "Invalid update request", answer, answer_size);
  }
  const char* why = "";
  if (!ota::fits(request, &why)) {
    return api_error(409, why, answer, answer_size);
  }
  if (!backend::request_update(request)) {
    return api_error(409, "An update is already running", answer, answer_size);
  }
  Serial.printf("# api: firmware update to %s requested\n", request.version);
  ok(answer, answer_size);
  return 202;
}

}  // namespace

void add_api_routes() {
  api_route("/api/v1/nfc/read", nfc_read);
  api_route("/api/v1/nfc/write", nfc_write);
  api_route("/api/v1/pin", set_pin);
  api_route("/api/v1/ota", start_update);
}

}  // namespace web
