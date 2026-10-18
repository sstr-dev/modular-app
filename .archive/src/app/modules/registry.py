"""Load trusted, configured module factories once at process startup."""

from collections.abc import Callable
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Literal, cast

from celery import Celery
from fastapi import APIRouter, FastAPI
from flask import Blueprint
from sqlalchemy import MetaData

from app.config.settings import Settings
from app.core.auth.models import AUTH_MODELS
from app.core.auth.policy import routes_with_context
from app.core.database.applications import ApplicationRecord
from app.core.database.base import Base
from app.core.database.datastore import Namespace, NamespaceItem
from app.core.database.menu import MenuLink, MenuOrdering
from app.core.workers.history import WorkerRecord

ModuleRole = Literal["api", "flask", "worker", "metadata"]


@dataclass(frozen=True)
class FrontendPage:
    """A module-owned Jinja page; sidebar links are optional section anchors."""

    title: str
    path: str
    template: Path
    sidebar: tuple[tuple[str, str], ...] = ()
    group: str | None = None
    frame_url: str | None = None
    external: bool = False
    icon: str | None = None
    icon_only: bool = False


@dataclass(frozen=True)
class Module:
    """Role-specific hooks returned by an installed Python module's factory."""

    name: str
    router: APIRouter | None = None
    register_worker: Callable[[Celery, Settings], None] | None = None
    models: tuple[type[Base], ...] = ()
    blueprint: Blueprint | None = None
    requires: tuple[str, ...] = ()
    frontend_pages: tuple[FrontendPage, ...] = ()
    static_dir: Path | None = None


def installed_modules(
    paths: tuple[str, ...] | None = None, *, role: ModuleRole = "api"
) -> tuple[Module, ...]:
    """Import allowlisted paths and fail early on invalid factories or duplicate names.

    Paths are deployment configuration, never client input. Import and factory errors
    deliberately fail startup instead of silently skipping a broken module.
    """
    paths = Settings().modules if paths is None else paths
    if len(paths) != len(set(paths)):
        raise ValueError("Duplicate module path")
    loaded: list[Module] = []
    for path in paths:
        if not path or not all(part.isidentifier() for part in path.split(".")):
            raise ValueError(f"Invalid module path: {path}")
        factory = getattr(import_module(path), "create_module", None)
        if not callable(factory):
            raise ValueError(f"Module {path} must export create_module(role)")
        descriptor = cast(Callable[[ModuleRole], object], factory)(role)
        if not isinstance(descriptor, Module) or not descriptor.name.strip():
            raise ValueError(f"Module {path} returned an invalid descriptor")
        if any(module.name == descriptor.name for module in loaded):
            raise ValueError(f"Duplicate module name: {descriptor.name}")
        loaded.append(descriptor)
    names = {module.name for module in loaded}
    for module in loaded:
        missing = set(module.requires) - names
        if missing:
            raise ValueError(f"Module {module.name} requires {sorted(missing)}")
    DatabaseRegistry(tuple(loaded))
    return tuple(loaded)


def register_modules(application: FastAPI, modules: tuple[Module, ...]) -> None:
    """Validate names before registering any HTTP routes."""
    names = [module.name for module in modules]
    if len(names) != len(set(names)):
        raise ValueError("Duplicate module name")
    for module in modules:
        if module.router is not None:
            for route in routes_with_context(module.router.routes):
                original = getattr(route, "original_route", route)
                if hasattr(original, "openapi_extra"):
                    extra = dict(original.openapi_extra or {})
                    action = "read" if set(route.methods) <= {"GET", "HEAD", "OPTIONS"} else "write"
                    extra.setdefault("x-permission", f"module:{module.name}:{action}")
                    original.openapi_extra = extra
            application.include_router(module.router)


class DatabaseRegistry:
    """Resolve explicitly registered tables and preserve module ownership."""

    def __init__(self, modules: tuple[Module, ...]) -> None:
        self.models: dict[str, type[Base]] = {}
        self.owners: dict[str, str] = {}
        self.metadata = MetaData(naming_convention=Base.metadata.naming_convention)
        core = Module(name="core.workers", models=(WorkerRecord,))
        navigation = Module(
            name="core.navigation", models=(ApplicationRecord, MenuLink, MenuOrdering)
        )
        datastore = Module(name="core.datastore", models=(Namespace, NamespaceItem))
        authentication = Module(name="core.auth", models=AUTH_MODELS)
        for module in (core, navigation, datastore, authentication, *modules):
            for model in module.models:
                if model.metadata is not Base.metadata:
                    raise ValueError(f"Model {model.__name__} must use the shared Base")
                key = model.__table__.key
                if key in self.models:
                    raise ValueError(f"Table {key} has multiple registrations")
                self.models[key] = model
                self.owners[key] = module.name
                model.__table__.to_metadata(self.metadata)
        # Resolve foreign keys now so omitted schema dependencies fail at startup.
        for table in self.metadata.tables.values():
            for foreign_key in table.foreign_keys:
                _ = foreign_key.column

    def lookup(self, table: str) -> type[Base]:
        """Look up an allowlisted model; this does not expose generic HTTP CRUD."""
        return self.models[table]


def registered_metadata(settings: Settings | None = None) -> MetaData:
    """Include only declared schema models, independently of runtime modules."""
    settings = settings or Settings()
    return DatabaseRegistry(installed_modules(settings.schema_modules, role="metadata")).metadata
