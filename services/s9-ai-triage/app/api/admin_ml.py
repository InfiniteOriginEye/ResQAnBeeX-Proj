"""Authenticated ML versioning admin endpoints (/api/v1/admin/ml/*)."""

from typing import Any

from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from app.api.auth import verify_api_key
from app.ml.versioning import list_available_versions, read_current_version, set_current_version

router = APIRouter(prefix="/api/v1/admin/ml", tags=["ml-admin"])


class MlVersionItem(BaseModel):
    version: str
    has_model: bool
    meta: dict[str, Any]
    is_current: bool


class MlVersionsResponse(BaseModel):
    current_version: str | None
    versions: list[MlVersionItem]


class MlSwitchResponse(BaseModel):
    switched: bool
    version: str
    note: str


@router.get(
    "/versions",
    response_model=MlVersionsResponse,
    dependencies=[
        Depends(verify_api_key),
        Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.READ)),
    ],
)
async def get_ml_versions() -> MlVersionsResponse:
    try:
        current: str | None = read_current_version()
    except (FileNotFoundError, ValueError):
        current = None
    raw_versions = list_available_versions()
    items = [
        MlVersionItem(
            version=item["version"],
            has_model=bool(item["has_model"]),
            meta=item["meta"],
            is_current=(item["version"] == current),
        )
        for item in raw_versions
    ]
    return MlVersionsResponse(current_version=current, versions=items)


@router.post(
    "/switch",
    response_model=MlSwitchResponse,
    dependencies=[
        Depends(verify_api_key),
        Depends(authorize(ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.WRITE)),
    ],
)
async def switch_ml_version(
    version: str = Query(..., min_length=1),
) -> MlSwitchResponse:
    try:
        set_current_version(version)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return MlSwitchResponse(
        switched=True,
        version=version,
        note="Restart S9 to apply the new version",
    )
