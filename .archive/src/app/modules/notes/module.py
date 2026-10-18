"""Register the optional notes API and frontend; no additional schema is needed."""

from pathlib import Path

from app.modules.registry import FrontendPage, Module, ModuleRole


def create_module(role: ModuleRole) -> Module:
    if role != "api":
        return Module(name="notes")
    from app.modules.notes.api import create_router

    template = Path(__file__).resolve().parents[2] / "frontend/modules/notes/editor.html"
    return Module(
        name="notes", router=create_router(),
        frontend_pages=(FrontendPage("Notes", "/notes", template),),
    )
