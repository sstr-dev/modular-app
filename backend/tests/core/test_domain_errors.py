"""DomainError is answered like HTTPException by the global handler."""

import httpx2 as httpx
import pytest
from fastapi import Depends, FastAPI

from app.core.exceptions import DomainError, domain_error_handler
from app.main import app as main_app

pytestmark = pytest.mark.anyio


def failing_dependency() -> None:
    raise DomainError(status_code=409, detail="Busy")


async def test_routes_and_dependencies_answer_with_detail():
    app = FastAPI()
    app.add_exception_handler(DomainError, domain_error_handler)

    @app.get("/route")
    async def route() -> None:
        raise DomainError(status_code=404, detail="Not here")

    @app.get("/dependency", dependencies=[Depends(failing_dependency)])
    async def dependency() -> None:
        return None

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        route_response = await client.get("/route")
        dependency_response = await client.get("/dependency")
    assert (route_response.status_code, route_response.json()) == (
        404,
        {"detail": "Not here"},
    )
    assert (dependency_response.status_code, dependency_response.json()) == (
        409,
        {"detail": "Busy"},
    )


def test_registered_on_the_application():
    assert main_app.exception_handlers[DomainError] is domain_error_handler
