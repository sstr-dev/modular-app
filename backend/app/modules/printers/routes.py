"""All HTTP routers of the printer module, in registration order.

`app.api.main` includes `ROUTERS`; importing this module also registers the
JSON-RPC methods of the live dashboard and NFC scans.
"""

from fastapi import APIRouter

from app.modules.printers import backup, operations, router, storage_references
from app.modules.printers.camera import media as print_media
from app.modules.printers.camera import router as camera
from app.modules.printers.dashboard import fleet, live, overview
from app.modules.printers.files import router as files
from app.modules.printers.history import export
from app.modules.printers.inventory import router as inventory
from app.modules.printers.materials import library, profiles
from app.modules.printers.nfc import bindings, profile_tags, readers, scans
from app.modules.printers.power import costs, energy
from app.modules.printers.power import live as plug_live

# Imported for their RPC registrations (printers.subscribe, nfc.scans.subscribe).
RPC_MODULES = (live, scans)
STORAGE_MODULES = (storage_references,)

ROUTERS: tuple[APIRouter, ...] = (
    router.router,
    overview.router,
    fleet.router,
    library.router,
    profiles.router,
    profile_tags.router,
    readers.router,
    bindings.router,
    scans.router,
    backup.router,
    costs.router,
    energy.router,
    plug_live.live_router,
    export.router,
    files.router,
    inventory.router,
    operations.router,
    camera.router,
    print_media.router,
)
