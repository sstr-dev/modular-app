"""HTTP adapters: validate input, apply dependencies and call domain services."""

from fastapi import APIRouter

router = APIRouter(prefix="/blueprint", tags=["blueprint"])
