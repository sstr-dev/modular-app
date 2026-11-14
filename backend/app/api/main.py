from fastapi import APIRouter

from app.api import rpc
from app.api.routes import health
from app.core.config import get_app_settings
from app.modules.agents import router as agents
from app.modules.api_keys import router as api_keys
from app.modules.app_settings import router as app_settings
from app.modules.apps import router as apps
from app.modules.audit import router as audit
from app.modules.auth import oidc
from app.modules.auth import router as auth
from app.modules.datastore import router as datastore
from app.modules.jobs import router as jobs
from app.modules.notes import router as notes
from app.modules.notifications import router as notifications
from app.modules.plugins import router as plugins
from app.modules.plugins.registry import INSTALLED_PLUGINS
from app.modules.printers import backup as printer_backup
from app.modules.printers import costs as printer_costs
from app.modules.printers import dashboard as printer_dashboard
from app.modules.printers import energy as printer_energy
from app.modules.printers import export as printer_export
from app.modules.printers import filaments, profile_tags
from app.modules.printers import files as print_files
from app.modules.printers import fleet as printer_fleet
from app.modules.printers import (
    live as printer_live,  # noqa: F401 -- registers RPC methods
)
from app.modules.printers import nfc as printer_nfc
from app.modules.printers import operations as printer_operations
from app.modules.printers import profiles as filament_profiles
from app.modules.printers import router as printers
from app.modules.printers.inventory import router as spool_inventory
from app.modules.production import router as production
from app.modules.rbac import router as rbac
from app.modules.users import router as users
from app.modules.workers import router as workers

api_router = APIRouter()
api_router.include_router(agents.router)
api_router.include_router(plugins.router)
api_router.include_router(plugins.menu_router)
plugins.register_plugin_routes(api_router, INSTALLED_PLUGINS)
api_router.include_router(auth.router)
api_router.include_router(oidc.router)
api_router.include_router(app_settings.router)
api_router.include_router(datastore.router)
api_router.include_router(users.router)
api_router.include_router(health.router)
api_router.include_router(notifications.router)
api_router.include_router(notes.router)
api_router.include_router(printers.router)
api_router.include_router(printer_dashboard.router)
api_router.include_router(printer_fleet.router)
api_router.include_router(filaments.router)
api_router.include_router(filament_profiles.router)
api_router.include_router(profile_tags.router)
api_router.include_router(printer_nfc.router)
api_router.include_router(printer_backup.router)
api_router.include_router(printer_costs.router)
api_router.include_router(printer_energy.router)
api_router.include_router(printer_energy.live_router)
api_router.include_router(printer_export.router)
api_router.include_router(print_files.router)
api_router.include_router(spool_inventory.router)
api_router.include_router(production.router)
api_router.include_router(printer_operations.router)
api_router.include_router(rpc.router)
api_router.include_router(jobs.router)
api_router.include_router(audit.router)
api_router.include_router(api_keys.router)
api_router.include_router(api_keys.own_router)
api_router.include_router(rbac.router)
api_router.include_router(apps.router)
api_router.include_router(workers.router)

if get_app_settings().FASTAPI_ENV == "development":
    from app.api.routes import private

    api_router.include_router(private.router)
