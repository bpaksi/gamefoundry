from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from src.config import Settings
from src.gameart import (
    AssetNotFoundError,
    CachedFileNotFoundError,
    DatabaseUnavailableError,
    InvalidFilePathError,
    get_asset,
    get_asset_file,
    get_facets,
    search_assets,
)
from src.gameart.ondemand import cache_asset_files

router = APIRouter(prefix="/api/art", tags=["gameart"])


def _settings(request: Request) -> Settings:
    return request.app.state.settings


@router.get("/search")
def art_search(
    request: Request,
    q: str | None = Query(default=None),
    art_type: str | None = Query(default=None, alias="type"),
    license_filter: str | None = Query(default=None, alias="license"),
    tags: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    try:
        return search_assets(
            _settings(request),
            q=q,
            art_type=art_type,
            license_filter=license_filter,
            tags=tags,
            limit=limit,
            offset=offset,
        )
    except DatabaseUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/facets")
def art_facets(
    request: Request,
    top_tags_limit: int = Query(default=50, ge=1, le=200, alias="topTagsLimit"),
) -> dict[str, Any]:
    try:
        return get_facets(_settings(request), top_tags_limit=top_tags_limit)
    except DatabaseUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/assets/{asset_id}")
def art_asset_detail(request: Request, asset_id: int) -> dict[str, Any]:
    try:
        return get_asset(_settings(request), asset_id)
    except DatabaseUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except AssetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/assets/{asset_id}/cache")
def art_asset_cache(request: Request, asset_id: int) -> dict[str, Any]:
    settings = _settings(request)
    if not settings.ondemand_cache:
        raise HTTPException(
            status_code=503,
            detail="On-demand catalog cache is disabled",
        )
    try:
        return cache_asset_files(settings, asset_id)
    except DatabaseUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except AssetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/assets/{asset_id}/files/{name:path}")
def art_asset_file(request: Request, asset_id: int, name: str) -> FileResponse:
    try:
        file_path, media_type = get_asset_file(_settings(request), asset_id, name)
    except InvalidFilePathError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except DatabaseUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (AssetNotFoundError, CachedFileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return FileResponse(path=file_path, media_type=media_type, filename=file_path.name)
