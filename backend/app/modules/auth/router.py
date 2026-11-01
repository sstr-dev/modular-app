import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.security import OAuth2PasswordRequestForm

from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse, Message
from app.modules.auth import service
from app.modules.auth.dependencies import (
    CurrentUser,
    SessionDep,
    TokenDep,
    get_client_ip,
    get_current_active_superuser,
)
from app.modules.auth.schemas import NewPassword, Token, UserSessionPublic
from app.modules.users import schemas as users_schemas

router = APIRouter(tags=["login"])


@router.post(
    "/login/access-token",
    summary="Login access token",
    description="OAuth2 compatible token login, get an access token for future requests",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
    response_model=Token,
)
async def login_access_token(
    request: Request,
    session: SessionDep,
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
) -> Any:
    """
    OAuth2 compatible token login, get an access token for future requests
    """
    try:
        return await service.handle_login_access_token(
            client_ip=get_client_ip(request),
            user_agent=request.headers.get("user-agent", ""),
            session=session,
            email=form_data.username,
            password=form_data.password,
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post(
    "/login/test-token",
    response_model=users_schemas.UserPublic,
    summary="Test token",
    description="Test access token",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
def test_token(current_user: CurrentUser) -> Any:
    """
    Test access token
    """
    try:
        return service.handle_test_token(current_user=current_user)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post(
    "/password-recovery/{email}",
    summary="Recover password",
    description="Password Recovery",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
    response_model=Message,
)
async def recover_password(email: str, session: SessionDep) -> Any:
    """
    Password Recovery
    """
    try:
        return await service.handle_recover_password(email=email, session=session)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post(
    "/reset-password/",
    summary="Reset password",
    description="Reset password",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
    response_model=Message,
)
async def reset_password(session: SessionDep, body: NewPassword) -> Any:
    """
    Reset password
    """
    try:
        return await service.handle_reset_password(session=session, body=body)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post(
    "/password-recovery-html-content/{email}",
    dependencies=[Depends(get_current_active_superuser)],
    response_class=HTMLResponse,
    summary="Recover password html content",
    description="HTML Content for Password Recovery",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def recover_password_html_content(
    email: str, session: SessionDep
) -> HTMLResponse:
    """
    HTML Content for Password Recovery
    """
    try:
        email_data = await service.handle_recover_password_html_content(
            email=email, session=session
        )
        return HTMLResponse(
            content=email_data.html_content, headers={"subject:": email_data.subject}
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/login/sessions", response_model=list[UserSessionPublic])
async def read_sessions(
    session: SessionDep, current_user: CurrentUser, token: TokenDep
):
    return await service.list_user_sessions(session, current_user, token)


@router.delete("/login/sessions/{session_id}", response_model=Message)
async def revoke_session(
    session_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
):
    try:
        await service.revoke_user_session(session, current_user, session_id)
    except DomainError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    return {"message": "Session revoked"}


@router.post("/login/logout", response_model=Message)
async def logout(session: SessionDep, current_user: CurrentUser, token: TokenDep):
    if not token:
        raise HTTPException(400, "Bearer token required")
    try:
        await service.logout(session, current_user, token)
    except DomainError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    return {"message": "Logged out"}
