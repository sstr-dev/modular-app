#include "net/pairing.h"

#include <Arduino.h>

#include <cstdio>
#include <cstring>

#include "net/http_client.h"
#include "version.h"

namespace pairing {
namespace {

// Task-local (backend task only).
backend::PairingStarted pairing;
bool open = false;
backend::Backoff backoff;
http::Response response;  // keeps 2 KB off the task stack

void offline(Step& out, const char* detail) {
  out.state = backend::LinkState::kOffline;
  std::snprintf(out.detail, sizeof(out.detail), "%s", detail);
  out.wait_ms = backoff.next_s() * 1000;
}

void failed(Step& out) {
  char failure[sizeof(Step::detail)];
  http::describe_failure(response, failure, sizeof(failure));
  offline(out, failure);
}

void waiting(Step& out) {
  out.state = backend::LinkState::kPairing;
  std::snprintf(out.code, sizeof(out.code), "%s", pairing.code);
  out.wait_ms = pairing.poll_seconds * 1000;
}

// Asks the server for a new code.
void request_code(const char* base, Step& out) {
  char body[192];
  backend::build_pairing_request(STATION_FIRMWARE_VERSION, body, sizeof(body));
  http::post_api(base, "/devices/pairing", body, nullptr, response);
  if (response.status != 201 ||
      !backend::parse_pairing_started(response.body, response.length, pairing)) {
    failed(out);
    return;
  }
  open = true;
  backoff.reset();
  Serial.printf("# server: pairing code %s - enter it under Administration > Devices\n",
                pairing.code);
  waiting(out);
}

// Asks whether the code was entered; takes the token once it was.
void poll(const char* base, Step& out) {
  char body[192];
  backend::build_poll_request(pairing.secret, body, sizeof(body));
  char path[64];
  std::snprintf(path, sizeof(path), "/devices/pairing/%s/poll", pairing.pairing_id);
  http::post_api(base, path, body, nullptr, response);
  if (response.status == 404) {  // expired: ask for a new code right away
    open = false;
    request_code(base, out);
    return;
  }
  if (response.status != 200) {
    failed(out);  // keep the code, retry
    return;
  }
  switch (backend::parse_poll(response.body, response.length, out.token, sizeof(out.token),
                              &out.pin, &out.has_pin)) {
    case backend::PollResult::kPending:
      backoff.reset();
      waiting(out);
      return;
    case backend::PollResult::kApproved:
      open = false;
      out.approved = true;
      return;
    case backend::PollResult::kInvalid:
      break;
  }
  offline(out, "bad answer");
}

}  // namespace

void step(const char* base_url, Step& out) {
  out = Step{};
  if (open) {
    poll(base_url, out);
  } else {
    request_code(base_url, out);
  }
}

void reset() {
  open = false;
  backoff.reset();
}

}  // namespace pairing
