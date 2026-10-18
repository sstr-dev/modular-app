"""Optional static-app manager with no worker or migration side effects."""

from pathlib import Path

from app.modules.registry import FrontendPage, Module, ModuleRole


def create_module(role: ModuleRole) -> Module:
    if role != "api":
        return Module(name="webapps")
    from app.modules.webapps.api import create_router

    frontend = Path(__file__).resolve().parents[2] / "frontend/modules/webapps"
    return Module(
        name="webapps",
        router=create_router(),
        frontend_pages=(
            FrontendPage(
                "Manager", "/webapps", frontend / "dashboard.html", group="Apps", icon="▦"
            ),
        ),
    )
