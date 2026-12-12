# Device Station Pattern

[Documentation](../README.md) · [System overview](system-overview.md) · [Devices](../guide/devices.md)

ESP32 spool stations talk to the server over plain HTTP with a long-lived
device token. For actions that must happen right away (NFC read and write,
firmware update, PIN) the server calls the station back with signed requests.

```mermaid
sequenceDiagram
    participant Station
    participant API as API process
    participant Admin

    Station->>API: POST /devices/pairing
    API-->>Station: Pairing request + 6-digit code
    Station->>Station: Show code on the display
    Admin->>API: Pair device (code, name, PIN)
    loop Every few seconds until approved
        Station->>API: POST /devices/pairing/{id}/poll
    end
    API-->>Station: Device token (dev.id.secret) + PIN hash
    loop Every 60 seconds
        Station->>API: POST /devices/heartbeat (Authorization: Device token)
        API-->>Station: Server time, command key, new token if rotated
    end
```

## Overview

- **Pairing** starts on the device: it asks for a code and shows it; an
  administrator enters it in **Administration → Devices**. Codes expire after
  10 minutes.
- **Token without expiry.** The server stores only a hash. A server outage of
  any length does not require pairing again; rotation hands out the new token
  in the next heartbeat and keeps the old one valid until it is used.
- **Heartbeats** carry firmware version, signal and uptime, and after a start
  or change the device inventory. Three missed heartbeats mark the device
  offline.
- **Server requests** go to the address the device reported, signed with the
  command key from a heartbeat reply. The device signs its answers too.

## Core Building Blocks

| Block | Where | Role |
| --- | --- | --- |
| Device API | `app/modules/devices/` | Pairing, tokens, heartbeat, inventory, firmware |
| Signed client | [`devices/remote.py`](../../backend/app/modules/devices/remote.py) | HMAC-signed requests to the station's local API |
| Firmware store | [`devices/firmware.py`](../../backend/app/modules/devices/firmware.py), blob namespace `device-firmware` | Uploaded or imported images, one per version, chip and board |
| Registry import | [`devices/firmware_source.py`](../../backend/app/modules/devices/firmware_source.py) | Versions from the Forgejo package registry |
| Station firmware | [`firmware/station/`](../../firmware/station/README.md) | NFC (PN532), scale, display, local page, OTA |

## Signed Server Request

```mermaid
sequenceDiagram
    participant API as API process
    participant Station

    API->>Station: POST /api/v1/nfc/read<br/>X-Station-Time, X-Station-Nonce, X-Station-Signature
    Station->>Station: Check signature, nonce unused, time within 30 s
    Station-->>API: Answer, signed the same way
    API->>API: Check answer signature
```

The signature is HMAC-SHA256 over method, path, time, nonce and body. Unsigned,
forged, repeated or old requests are rejected, so other LAN devices can neither
command a station nor fake its answers. The server needs to reach the station
on port 80; heartbeats and scans only need the other direction.

## Firmware Update

```mermaid
sequenceDiagram
    participant Admin
    participant API as API process
    participant Station

    Admin->>API: Update firmware (image for the station's chip and board)
    API->>Station: Signed POST /api/v1/ota (path, size, SHA-256, version)
    Station-->>API: Accepted
    Station->>API: GET /devices/firmware/{id}/image (device token)
    Station->>Station: Write inactive slot, check size and SHA-256, restart
    Station->>API: Heartbeat with the new version
    API->>API: Mark update done (or failed on error or timeout)
```

## Failure Behaviour

| Situation | Effect |
| --- | --- |
| Server unreachable | Station keeps working locally (scale, NFC, display) and retries |
| Device disabled | Requests answered with 403 until enabled again; the token stays |
| Device deleted or flash erased | Token gone; pair again |
| Update fails | Old firmware keeps running; update marked failed |

## Related Documents

- [Devices](../guide/devices.md): pairing, tokens, local page, firmware updates
- [Spool station firmware](../../firmware/station/README.md): build, flash, wiring
- [Spool inventory and NFC](spool-inventory-and-nfc.md): station scans and tag writes
