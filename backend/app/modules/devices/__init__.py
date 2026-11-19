"""LAN devices (spool station, later scales/displays) that call the API over HTTP.

A device pairs once: it requests a pairing code, shows it on its display, an
admin enters the code in the device list, and the device then fetches a
long-lived token (`dev.<id>.<secret>`, only its hash is stored). The token has
no expiry; it ends when an admin disables/deletes the device or rotates it.
Devices send `Authorization: Device <token>` (see `dependencies.CurrentDevice`).
"""
