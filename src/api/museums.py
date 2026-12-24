from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from src.museums import MuseumError, Museums, WorkNotFoundError

router = APIRouter(prefix="/api/museums", tags=["museums"])


def _museums(request: Request) -> Museums:
    return request.app.state.museums


@router.get("/search")
async def museum_search(
    request: Request,
    q: str = Query(min_length=1, max_length=200),
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=10_000),
) -> dict[str, Any]:
    if not q.strip():
        raise HTTPException(status_code=400, detail="Type something to search for")
    return await _museums(request).search(q.strip(), limit=limit, offset=offset)


@router.get("/{museum}/works/{work_id}")
async def museum_work(request: Request, museum: str, work_id: str) -> dict[str, Any]:
    try:
        return await _museums(request).work(museum, work_id)
    except WorkNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except MuseumError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
