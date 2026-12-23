from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from src.config import Settings
from src.references import (
    InvalidReferencePathError,
    ReferenceNotFoundError,
    ReferencesUnavailableError,
    get_reference,
    get_reference_file,
    list_collections,
    reindex_references,
    search_references,
)

router = APIRouter(prefix="/api/references", tags=["references"])


def _settings(request: Request) -> Settings:
    return request.app.state.settings


@router.get("/collections")
def references_collections(request: Request) -> dict[str, Any]:
    try:
        return list_collections(_settings(request))
    except ReferencesUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/search")
def references_search(
    request: Request,
    q: str | None = Query(default=None),
    collection: str | None = Query(default=None),
    modality: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    try:
        return search_references(
            _settings(request),
            q=q,
            collection=collection,
            modality=modality,
            limit=limit,
            offset=offset,
        )
    except ReferencesUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/lookup")
def references_lookup(
    request: Request,
    path: str = Query(..., min_length=1),
    max_chars: int = Query(default=8000, ge=200, le=50000, alias="maxChars"),
    offset_chars: int = Query(default=0, ge=0, alias="offsetChars"),
) -> dict[str, Any]:
    try:
        return get_reference(
            _settings(request),
            path=path,
            max_chars=max_chars,
            offset_chars=offset_chars,
        )
    except ReferencesUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except InvalidReferencePathError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ReferenceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/items/{ref_id}")
def references_item_detail(
    request: Request,
    ref_id: int,
    max_chars: int = Query(default=8000, ge=200, le=50000, alias="maxChars"),
    offset_chars: int = Query(default=0, ge=0, alias="offsetChars"),
) -> dict[str, Any]:
    try:
        return get_reference(
            _settings(request),
            ref_id=ref_id,
            max_chars=max_chars,
            offset_chars=offset_chars,
        )
    except ReferencesUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ReferenceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/files/{rel_path:path}")
def references_file(request: Request, rel_path: str) -> FileResponse:
    try:
        file_path, media_type = get_reference_file(_settings(request), rel_path)
    except InvalidReferencePathError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ReferenceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return FileResponse(path=file_path, media_type=media_type, filename=file_path.name)


@router.post("/reindex")
def references_reindex(request: Request) -> dict[str, Any]:
    return reindex_references(_settings(request))
