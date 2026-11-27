"""Which integrations exist and are set up (for showing their options)."""

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.dependencies import SessionDep
from app.integrations.base import integrations
from app.modules.auth.dependencies import get_current_user

router = APIRouter(
    prefix="/integrations",
    tags=["integrations"],
    dependencies=[Depends(get_current_user)],
)


class IntegrationPublic(BaseModel):
    key: str
    label: str
    description: str
    configured: bool
    capabilities: list[str]


@router.get("/", response_model=list[IntegrationPublic], summary="List integrations")
async def list_integrations(session: SessionDep) -> Any:
    """Integrations with whether they are configured (no connection test, no
    secrets); the frontend shows e.g. the Paperless search only when set up."""
    return [
        IntegrationPublic(
            key=item.key,
            label=item.label,
            description=item.description,
            configured=await item.client(session) is not None,
            capabilities=[capability.__name__ for capability in item.capabilities],
        )
        for item in integrations()
    ]
