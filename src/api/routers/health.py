"""The health endpoint (T12.3): up, and the store opens; nothing about the store or a user."""

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends

from src.api import deps, errors
from src.api.schemas.errors import ErrorBody
from src.api.schemas.health import Health
from src.services import health

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    operation_id="getHealth",
    response_model=Health,
    responses={503: {"model": ErrorBody, "description": "The store cannot be opened."}},
)
def get_health(store_path: Annotated[Path | None, Depends(deps.store_path)]) -> Health:
    """Answer ok when the store opens (or the API has none, in demo mode), else 503."""
    if not health.store_ready(store_path):
        raise errors.ApiError(503, errors.STORE_UNAVAILABLE)
    return Health(status="ok")
