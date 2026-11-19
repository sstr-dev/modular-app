# Devices

**Administration → Devices** lists LAN devices that report to this server over
HTTP, today the ESP32 spool station
([firmware](../firmware/station/README.md)). Only superusers see the page.

## Pairing

1. Start a device that has no token yet. It asks the server for a pairing code
   (`POST /api/v1/devices/pairing`) and shows **6 digits** on its display.
2. Click **Pair device**, enter the code, a name and a **PIN** (4–8 digits)
   for the device's [local page](#local-page).
3. The device asks for its token every few seconds and gets it once the code
   was entered. The list shows **Waiting for device** until then.

Codes are valid for 10 minutes (`DEVICE_PAIRING_MINUTES`). At most 20 pairing
requests can be open at once (`DEVICE_MAX_PENDING_PAIRINGS`); more get
`429`. Expired requests are removed.

## Tokens

A device keeps a long-lived token (`dev.<id>.<secret>`) and sends it with every
request as `Authorization: Device <token>`. The server stores only a hash.

- The token has **no expiry**. A server outage of any length does not require
  pairing again.
- **Disable** blocks the device (`403`) until it is enabled again; the token
  stays.
- **Rotate token**: the next heartbeat hands out a new token. The current token
  stays valid until the device uses the new one, so a lost response does not
  lock the device out. The list shows **New token pending** meanwhile.
- **Delete** revokes the token; the device has to pair again.

A device also has to pair again after its flash was erased.

Over plain HTTP the token travels unencrypted through the LAN; prefer HTTPS.
The spool station checks HTTPS certificates against the public CA bundle
(e.g. Let's Encrypt); self-signed certificates are not accepted.

## Online state

Devices send a heartbeat (`POST /api/v1/devices/heartbeat`) every 60 seconds
(`DEVICE_HEARTBEAT_SECONDS`) with firmware version, Wi-Fi signal and uptime. The
list shows the last contact, IP address and signal, and marks a device
**Offline** after 3 missed heartbeats (`DEVICE_OFFLINE_AFTER_HEARTBEATS`).

After a start and whenever it changes, a device also sends its **inventory**
(firmware, chip, memory, MAC address, NFC reader, display, scale, …). The row
menu's **Details** shows it together with the connection data (uptime, free
RAM). The inventory has flexible keys so newer firmware can add details
without a server update (at most 40 entries, texts up to 128 characters).

## Setting up the spool station

Over the station's serial console (115200 baud), see the
[firmware README](../firmware/station/README.md#server):

```
w "<ssid>" "<password>"
u https://farm.example.org
```

The station then shows its pairing code. Status: `u`; pair again: `u unpair`.

## NFC scans

A station sends every tag placed on its reader to `POST /api/v1/nfc/device-scans`.
The scan opens the *Tag scanned* dialog in the app and is listed under
**Recent scans** in the filament library (see
[scan actions](filaments.md#scan-actions)); the answer tells the station what
to show: spool or profile (name, material, `#RRGGBB` colour, remaining grams)
or *Unknown tag*. Stations never assign spools to printers on their own.

## Local page

A station serves a small web page in the LAN: open its IP address (shown
under **Details** and in the station's serial log) in a browser.

- **Status** (`/`, no login): firmware, uptime, Wi-Fi, server state, pairing
  code, NFC reader and tag, scale. Reloads every 10 seconds.
- **Settings** (`/settings`, PIN): change Wi-Fi or the server URL, unpair,
  restart. A login lasts until 15 minutes without a request; after 5 wrong
  PINs the login locks for 1 minute, doubling up to 15 minutes.

The PIN is set when pairing or later with **Set PIN** in the row menu (the
device must be online). The server sends the device only a PBKDF2 hash of the
PIN (10 000 rounds, random salt); neither the server nor the device stores the
PIN itself. A new PIN ends all logins; unpairing removes it. Without a PIN the
settings can only be changed over the serial console. The page is plain HTTP:
the PIN travels unencrypted through the LAN when you log in.

## Server requests to the device

Some features need the server to ask the device right away, for example
reading the tag on a station's reader in the filament library or **Set PIN**.
The server then calls the device's local API (`http://<device-ip>/api/v1/…`,
address from the inventory). Requests are signed with a **command key** the
device gets in a heartbeat reply (stored encrypted with `DB_ENC_KEY` on the
server): `X-Station-Time` (Unix seconds), `X-Station-Nonce` (random, accepted
once) and `X-Station-Signature` (HMAC-SHA256 over method, path, time, nonce
and body). The device rejects unsigned, forged, repeated and requests older
than 30 seconds, and signs its answer the same way, so other devices in the
LAN can neither command it nor fake its answers. The device's clock comes from
the server time in each heartbeat reply.

The server must reach the device on port 80 for this; heartbeats and scans
only need the other direction.

## Reaching the server from the LAN

The device needs the server's address in the network (for example
`http://192.168.1.10:8000`), not `localhost`. A development server started with
`--host 127.0.0.1` is not reachable from other devices; start it with
`--host 0.0.0.0` and allow the port in the firewall.

Pairing, rotation, PIN changes, other changes and deletion are written to the
audit log (`device.pair`, `device.rotate`, `device.pin`, `device.update`,
`device.delete`).
