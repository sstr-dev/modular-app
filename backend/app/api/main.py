from fastapi import APIRouter

from app.api import rpc
from app.api.routes import health
from app.core.config import get_app_settings
from app.integrations import router as integrations
from app.modules.agents import router as agents
from app.modules.api_keys import router as api_keys
from app.modules.app_settings import router as app_settings
from app.modules.apps import router as apps
from app.modules.assets import attachment_router as asset_attachments
from app.modules.assets import cmdb_router as asset_cmdb
from app.modules.assets import register_router as asset_registers
from app.modules.assets import router as assets
from app.modules.assets import transfer_router as asset_transfer
from app.modules.audit import router as audit
from app.modules.auth import oidc
from app.modules.auth import router as auth
from app.modules.datastore import router as datastore
from app.modules.devices import router as devices
from app.modules.jobs import router as jobs
from app.modules.layouts import router as layouts
from app.modules.maintenance import router as maintenance
from app.modules.notes import router as notes
from app.modules.notifications import router as notifications
from app.modules.plugins import router as plugins
from app.modules.plugins.registry import INSTALLED_PLUGINS
from app.modules.printers import routes as printer_routes
from app.modules.production import router as production
from app.modules.rbac import router as rbac
from app.modules.users import router as users
from app.modules.workers import router as workers

api_router = APIRouter()
api_router.include_router(agents.router)
api_router.include_router(devices.router)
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
for printer_router in printer_routes.ROUTERS:
    api_router.include_router(printer_router)
api_router.include_router(production.router)
api_router.include_router(maintenance.router)
# Before assets.router: its /assets/{asset_id} would catch /assets/documents.
api_router.include_router(asset_attachments.router)
api_router.include_router(asset_transfer.router)
api_router.include_router(asset_registers.router)
api_router.include_router(asset_cmdb.catalog_router)
api_router.include_router(asset_cmdb.router)
api_router.include_router(assets.router)
api_router.include_router(layouts.router)
api_router.include_router(integrations.router)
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
