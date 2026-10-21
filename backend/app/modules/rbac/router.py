from fastapi import APIRouter

from app.modules.rbac import permissions, roles

router = APIRouter()
router.include_router(roles.router)
router.include_router(permissions.router)
