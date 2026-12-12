# Re-pair a Station or Recover an Update

[Runbooks](README.md) · [Devices](../guide/devices.md) · [Device station pattern](../architecture/device-station-pattern.md) · [Station firmware](../../firmware/station/README.md)

A station pairs again after its token is gone (device deleted, `u unpair`,
full flash erase). A failed over-the-air update leaves the old firmware
running; a broken firmware needs USB once.

```mermaid
flowchart TB
    symptom["Station not working"]
    shows{"What does the display show?"}
    code["Pairing code"]
    disabled["Disabled (403)"]
    offline["Backend offline"]
    dead["No start / boot loop"]
    pair["Pair device:<br/>code, name, PIN"]
    enable["Enable in Administration → Devices"]
    network["Check server URL, Wi-Fi,<br/>port 80 from server to station"]
    usb["Flash over USB:<br/>pio run -e esp32s3 -t upload"]

    symptom --> shows
    shows --> code --> pair
    shows --> disabled --> enable
    shows --> offline --> network
    shows --> dead --> usb --> pair
```

## Re-pair

1. If the old entry still exists, delete it in **Administration → Devices**
   (or use `u unpair` on the serial console to start fresh).
2. The station requests a code and shows six digits.
3. **Pair device**: enter code, name and a PIN for the local page. Codes are
   valid for 10 minutes.

Wi-Fi, server URL and scale calibration are kept unless the flash was fully
erased; after a full erase set Wi-Fi and server URL again (serial commands or
setup) and calibrate the scale.

## Failed Update

- The device list shows the update as **failed** (wrong hash, download error,
  image rejected, or no report within `DEVICE_UPDATE_TIMEOUT_MINUTES`). The old
  firmware keeps running.
- Check that the station reaches the server URL it was set up with and that
  the server reaches the station on port 80.
- Upload a new image with a higher version if the image was rejected, then
  **Update firmware** again.
- If the station does not start any more, flash over USB (hold BOOT, press
  RESET if the upload does not connect); NVS settings survive a normal upload.

## Verify

- The device is **Online**, shows the expected firmware version and a recent
  heartbeat.
- A tag placed on the reader opens the scan dialog in the app.
