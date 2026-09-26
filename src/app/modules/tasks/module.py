"""Task module entry point selected through APP_MODULES at process startup."""

from app.modules.registry import Module, ModuleRole
from app.modules.tasks.models import TaskRecord


def create_module(role: ModuleRole) -> Module:
    """Load only the role's adapter; model registration is available to Alembic."""
    if role == "api":
        from app.modules.tasks.api import create_router

        return Module(name="tasks", router=create_router(), models=(TaskRecord,))
    if role == "flask":
        from app.modules.tasks.flask import create_blueprint

        return Module(name="tasks", blueprint=create_blueprint(), models=(TaskRecord,))
    if role == "worker":
        from app.modules.tasks.worker import register_worker

        return Module(name="tasks", register_worker=register_worker, models=(TaskRecord,))
    return Module(name="tasks", models=(TaskRecord,))
