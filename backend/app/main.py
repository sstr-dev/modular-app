import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import sentry_sdk
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.routing import APIRoute

from app.api.main import api_router
from app.core.config import get_app_settings, get_database_settings
from app.core.database import database_scope
from app.core.domain_events import EVENTS, register_events
from app.core.exceptions import (
    DomainError,
    domain_error_handler,
    validation_error_handler,
)
from app.core.lifecycle import emit_lifecycle, register_lifecycle_events
from app.core.logging import setup_logging
from app.modules.app_settings import sections as module_settings
from app.modules.assets.reminders import AssetReminders
from app.modules.jobs.events import RuleReceiver
from app.modules.maintenance.reminders import MaintenanceReminders
from app.modules.notifications.dispatcher import NotificationDispatcher
from app.modules.notifications.event_handlers import register_event_handlers
from app.modules.plugins.config import get_settings as get_plugin_settings
from app.modules.plugins.registry import INSTALLED_PLUGINS
from app.modules.plugins.router import dynamic_routes
from app.modules.plugins.service import PluginManager
from app.modules.printers.camera.capture import PrintCapture
from app.modules.printers.camera.feed import hub as camera_hub
from app.modules.printers.config import get_settings as get_printer_settings
from app.modules.printers.files.service import migrate_legacy_files
from app.modules.printers.history.tracking import PrintTracker
from app.modules.printers.inventory.usage import PendingUsageRetry, UsageRecorder
from app.modules.printers.nfc.scans import ScanWatcher
from app.modules.printers.offline_watch import OfflineWatch
from app.modules.printers.power.auto_power import AutoPowerOff
from app.modules.production.runner import ProductionRunner

logger = logging.getLogger(__name__)

FRONTEND_DIR = Path(__file__).resolve().parent / "frontend"


def custom_generate_unique_id(route: APIRoute) -> str:
    tag = route.tags[0] if route.tags else "api"
    return f"{tag}-{route.name}"


# def run_migrations() -> None:
#    """Alembic-Migration (upgrade head)."""
#    from alembic.config import Config
#
#    from alembic import command
#
#    alembic_cfg = Config("alembic.ini")
#    alembic_cfg.set_main_option(
#        "script_location",
#        str(__import__("pathlib").Path(__file__).resolve().parent.parent / "alembic"),
#    )
#    command.upgrade(alembic_cfg, "head")


async def migrate_print_files(session_factory) -> None:
    """Move print files from PRINT_FILES_DIR into the blob store (idempotent)."""
    try:
        async with session_factory() as session:
            moved = await migrate_legacy_files(session)
        if moved:
            logger.info("Moved %s print files into blob storage", moved)
    except Exception as exc:
        logger.error("Print file migration failed (%s)", type(exc).__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Fail at startup, not on every printer request, when printer settings are
    # inconsistent (e.g. SPOOLMAN_URL and FILAMAN_URL without SPOOL_INVENTORY).
    get_printer_settings()
    async with database_scope(get_database_settings()) as session_factory:
        app.state.module_session_factory = session_factory
        module_settings.bind(session_factory)
        logger.info("Backend started")
        await migrate_print_files(session_factory)
        # Skip migrations in app context if configured (e.g. in Docker where entrypoint handles it)
        # if os.getenv("RUN_MIGRATIONS_IN_APP", "true").lower() == "true":
        #    from starlette.concurrency import run_in_threadpool
        #    try:
        #        await run_in_threadpool(run_migrations)
        #        logger.info("Database migrations checked/applied")
        #    except Exception as e:
        #        logger.error(f"Error running migrations in app startup: {e}")
        #        # We don't raise here to allow app to try starting, or we could raise to fail hard.
        #        # Given entrypoint handles it in prod, this is mostly for dev safety.
        #        raise e
        # else:
        #    logger.info("Skipping in-app migrations (RUN_MIGRATIONS_IN_APP is false)")
        # scheduler.add_job(
        #    sync_all,
        #    "interval",
        #    minutes=settings.SYNC_INTERVAL_MINUTES,
        # )
        # scheduler.add_job(
        #    health_check_all,
        #    "interval",
        #    minutes=settings.HEALTH_CHECK_INTERVAL_MINUTES,
        # )
        # scheduler.start()

        plugin_settings = get_plugin_settings()
        dev_dir = plugin_settings.PLUGINS_DEV_DIR
        if dev_dir and get_app_settings().FASTAPI_ENV != "development":
            logger.warning("PLUGINS_DEV_DIR is ignored outside development")
            dev_dir = None
        manager = PluginManager(
            session_factory,
            INSTALLED_PLUGINS,
            plugins_dir=plugin_settings.PLUGINS_DIR,
            dev_dir=dev_dir,
            routes_changed=dynamic_routes(app, get_app_settings().API_V1_STR),
        )
        app.state.plugin_manager = manager
        app.state.event_bus = manager.events
        register_events(manager.events)
        register_lifecycle_events(manager.events)
        job_rules = RuleReceiver(manager.events, session_factory)
        for event in EVENTS:
            job_rules.bind(event)
        app.state.job_rules = job_rules
        manager.job_rules = job_rules.bind
        event_examples = register_event_handlers(manager.events)
        print_tracker = PrintTracker(manager.events, session_factory)
        usage_recorder = UsageRecorder(manager.events, session_factory)
        print_capture = PrintCapture(manager.events, session_factory)
        scan_watcher = ScanWatcher(manager.events, session_factory)
        notifier = NotificationDispatcher(manager.events, session_factory)
        auto_power = AutoPowerOff(session_factory)
        asset_reminders = AssetReminders(session_factory)
        maintenance_reminders = MaintenanceReminders(session_factory)
        usage_retry = PendingUsageRetry(session_factory)
        offline_watch = OfflineWatch(session_factory)
        production_runner = ProductionRunner(manager.events, session_factory)
        app.state.production_runner = production_runner
        session_factory.configure(info={"event_bus": manager.events})
        try:
            await manager.start()
            await emit_lifecycle(manager.events, "app.started", "fastapi", app)
            production_runner.start()
            auto_power.start()
            asset_reminders.start()
            maintenance_reminders.start()
            usage_retry.start()
            offline_watch.start()
            print_capture.start()
            yield
        finally:
            try:
                await emit_lifecycle(manager.events, "app.stopping", "fastapi", app)
            finally:
                job_rules.close()
                print_tracker.close()
                usage_recorder.close()
                scan_watcher.close()
                await notifier.close()
                await auto_power.close()
                await asset_reminders.close()
                await maintenance_reminders.close()
                await usage_retry.close()
                await offline_watch.close()
                await print_capture.close()
                camera_hub.close()
                await production_runner.close()
                del app.state.production_runner
                del app.state.job_rules
                event_examples.close()
                try:
                    await manager.close()
                finally:
                    del app.state.event_bus
                    del app.state.plugin_manager
                    del app.state.module_session_factory
                    module_settings.bind(None)
            # scheduler.shutdown()
            logger.info("Backend stopping")


def create_app() -> FastAPI:
    settings = get_app_settings()
    setup_logging(settings)

    if settings.SENTRY_DSN and settings.FASTAPI_ENV != "development":
        sentry_sdk.init(
            dsn=str(settings.SENTRY_DSN),
            environment=settings.FASTAPI_ENV,
            enable_tracing=True,
        )

    show_docs = settings.FASTAPI_ENV in {"development", "test"}

    app = FastAPI(
        title=settings.PROJECT_NAME,
        lifespan=lifespan,
        openapi_url=(f"{settings.API_V1_STR}/openapi.json" if show_docs else None),
        docs_url="/docs" if show_docs else None,
        redoc_url="/redoc" if show_docs else None,
        generate_unique_id_function=custom_generate_unique_id,
    )
    app.add_exception_handler(DomainError, domain_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)

    if settings.all_cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.all_cors_origins,
            allow_credentials="*" not in settings.all_cors_origins,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    app.include_router(api_router, prefix=settings.API_V1_STR)
    if settings.SERVE_FRONTEND:
        # before use build with: bun run build
        # debug frontend with: bun run dev --host
        app.frontend("/", directory=settings.SERVE_FRONTEND_PATH or FRONTEND_DIR)
    return app


app = create_app()


# from collections.abc import AsyncGenerator
# from contextlib import asynccontextmanager
# from pathlib import Path
#
# import sentry_sdk
# from fastapi import FastAPI
# from fastapi.routing import APIRoute
# from starlette.middleware.cors import CORSMiddleware
#
# from app.api.main import api_router
# from app.core.config import settings
# from app.core.db import engine
# from app.core.logging import setup_logging
#
# setup_logging()
# logger = __import__("logging").getLogger(__name__)
#
#
# FRONTEND_DIR = Path(__file__).parent / "frontend"
#
#
# def custom_generate_unique_id(route: APIRoute) -> str:
#    return f"{route.tags[0]}-{route.name}"
#
#
# if settings.SENTRY_DSN and settings.FASTAPI_ENV != "development":
#    sentry_sdk.init(dsn=str(settings.SENTRY_DSN), enable_tracing=True)
#
#

#
#
# @asynccontextmanager
# async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
#    logger.info("Starting backend...")
#

#
#    try:
#        yield
#    finally:
#        await engine.dispose()
#
#
# app = FastAPI(
#    lifespan=lifespan,
#    title=settings.PROJECT_NAME,
#    openapi_url=f"{settings.API_V1_STR}/openapi.json",
#    generate_unique_id_function=custom_generate_unique_id,
# )
# if settings.all_cors_origins:
#    app.add_middleware(
#        CORSMiddleware,
#        # allow_origins=[str(origin).strip("/") for origin in settings.BACKEND_CORS_ORIGINS],
#        allow_origins=settings.all_cors_origins,
#        allow_credentials=True,
#        allow_methods=["*"],
#        allow_headers=["*"],
#        # allow_private_network=True,
#    )
# app.include_router(api_router, prefix=settings.API_V1_STR)
#
## vite build not working, fix later

#
#
## interim direct to the folder (not the solution)
## if (
##    settings.SERVE_FRONTEND
##    and settings.SERVE_FRONTEND_PATH
##    and settings.SERVE_FRONTEND_PATH.exists()
## ):
##    app.frontend("/", directory=settings.SERVE_FRONTEND_PATH)
#
