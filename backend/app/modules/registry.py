"""Explicit model loading for application lifespan and worker resource setup."""

from importlib import import_module

from app.core.models import mapper_registry


def load_models() -> None:
    # import_module("app.core.datastore")
    for domain in (
        "auth",
        "app_settings",
        "agents",
        "assets",
        "devices",
        "printers",
        "production",
        "maintenance",
        "datastore",
        "plugins",
        "rbac",
        "users",
        "api_keys",
        "audit",
        "apps",
        "notes",
        "jobs",
    ):
        import_module(f"app.modules.{domain}.models")
    mapper_registry.configure()
