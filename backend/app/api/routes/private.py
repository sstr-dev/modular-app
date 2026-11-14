from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.database import commit
from app.core.dependencies import SessionDep
from app.core.schemas import ErrorResponse
from app.core.security import get_password_hash_async
from app.modules.users.models import User
from app.modules.users.schemas import UserPublic

router = APIRouter(tags=["private"], prefix="/private")


class PrivateUserCreate(BaseModel):
    email: str
    password: str
    full_name: str
    is_verified: bool = False


@router.post(
    "/users/",
    response_model=UserPublic,
    responses={409: {"model": ErrorResponse, "description": "Conflicting data"}},
)
async def create_user(user_in: PrivateUserCreate, session: SessionDep) -> Any:
    """
    Create a new user.
    """
    user = User(
        email=user_in.email,
        full_name=user_in.full_name,
        hashed_password=await get_password_hash_async(user_in.password),
    )

    session.add(user)
    await commit(session)

    return user
