"""Flask JSON endpoints and a server-rendered Jinja task manager."""

import asyncio
from typing import cast
from uuid import UUID

from flask import Blueprint, Response, current_app, jsonify, render_template, request
from pydantic import ValidationError

from app.config.settings import Settings
from app.modules.tasks.domain import (
    AddPayload,
    DispatchError,
    ExamplePayload,
    ProgressPayload,
    ReversePayload,
    TaskConflictError,
    TaskNotFoundError,
    TaskStatus,
)
from app.tasks.services import task_service_scope


def create_blueprint() -> Blueprint:
    """Expose the same durable task operations for standalone Flask deployments."""
    blueprint = Blueprint("tasks", __name__)

    async def handle(action: str, task_id: UUID | None = None) -> Response | str:
        settings = cast(Settings, current_app.extensions["settings"])
        async with task_service_scope(settings) as service:
            if action in {"create", "add", "progress", "reverse"}:
                model = (
                    ReversePayload
                    if action == "reverse"
                    else ProgressPayload
                    if action == "progress"
                    else AddPayload
                    if action == "add"
                    else ExamplePayload
                )
                payload = model.model_validate(request.get_json())
                return jsonify((await service.create(payload)).model_dump(mode="json"))
            if action in {"cancel", "retry", "get"}:
                if task_id is None:
                    raise TaskNotFoundError(task_id)
                if action == "cancel":
                    record = await service.cancel(task_id)
                elif action == "retry":
                    record = await service.retry(task_id)
                else:
                    record = await service.get(task_id)
                if record is None:
                    raise TaskNotFoundError(task_id)
                return jsonify(record.model_dump(mode="json"))
            limit = int(request.args.get("limit", "20"))
            offset = int(request.args.get("offset", "0"))
            if not 1 <= limit <= 100 or offset < 0:
                raise ValueError("Invalid pagination")
            status = request.args.get("status")
            page = await service.list(
                limit=limit, offset=offset, status=TaskStatus(status) if status else None
            )
            if action == "index":
                return render_template("tasks.html", page=page)
            return jsonify(page.model_dump(mode="json"))

    def respond(action: str, task_id: UUID | None = None) -> tuple[Response | str, int]:
        try:
            result = asyncio.run(handle(action, task_id))
            return result, 202 if action in {
                "create",
                "add",
                "progress",
                "reverse",
                "retry",
            } else 200
        except ValidationError, ValueError:
            return jsonify(error="Invalid task input or pagination"), 422
        except TaskNotFoundError:
            return jsonify(error="Task not found"), 404
        except TaskConflictError as error:
            return jsonify(error=str(error)), 409
        except DispatchError as error:
            return jsonify(error="Task dispatch unavailable", task_id=str(error.task_id)), 503

    @blueprint.get("/")
    def index() -> tuple[Response | str, int]:
        return respond("index")

    @blueprint.get("/api/v1/tasks")
    def list_tasks() -> tuple[Response | str, int]:
        return respond("list")

    @blueprint.post("/api/v1/tasks/example")
    def create_task() -> tuple[Response | str, int]:
        return respond("create")

    @blueprint.post("/api/v1/tasks/reverse")
    def create_reverse() -> tuple[Response | str, int]:
        return respond("reverse")

    @blueprint.post("/api/v1/tasks/progress")
    def create_progress() -> tuple[Response | str, int]:
        return respond("progress")

    @blueprint.post("/api/v1/tasks/add")
    def create_addition() -> tuple[Response | str, int]:
        return respond("add")

    @blueprint.get("/api/v1/tasks/<uuid:task_id>")
    def get_task(task_id: UUID) -> tuple[Response | str, int]:
        return respond("get", task_id)

    @blueprint.post("/api/v1/tasks/<uuid:task_id>/cancel")
    def cancel_task(task_id: UUID) -> tuple[Response | str, int]:
        return respond("cancel", task_id)

    @blueprint.post("/api/v1/tasks/<uuid:task_id>/retry")
    def retry_task(task_id: UUID) -> tuple[Response | str, int]:
        return respond("retry", task_id)

    return blueprint
