from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import DB_PATH, PROJECTS_DIR
from app.db import get_asset, get_stats, init_db, search_assets
from app.indexer import run_index
from app.projects import (
    build_prompt_pack,
    delete_pack_asset,
    list_pack_assets,
    list_packs,
    list_projects,
    load_project_context,
    save_project_context,
    upsert_pack_asset,
)

APP_DIR = Path(__file__).parent
WEB_OUT_DIR = APP_DIR.parent / "web" / "out"
FALLBACK_STATIC_DIR = APP_DIR / "static"

app = FastAPI(
    title="gamefoundry",
    description="Project-driven game asset workbench, OpenGameArt explorer, and Prompt + Reference Pack builder.",
    version="0.2.0",
)

_index_lock = threading.Lock()
_index_state: dict[str, Any] = {
    "running": False,
    "message": "Idle",
    "details": {},
    "error": None,
}


class IndexRequest(BaseModel):
    repos: list[str] | None = None
    discover: bool = True


class ProjectContextPayload(BaseModel):
    name: str = ""
    genre: str = ""
    art_style: str = ""
    color_palette: str = ""
    audio_vibe: str = ""
    voice_direction: str = ""
    allowed_licenses: list[str] = Field(default_factory=list)
    negative_constraints: str = ""
    pinned_assets: list[dict[str, Any]] = Field(default_factory=list)


class PackAssetPayload(BaseModel):
    id: str = ""
    title: str = Field(..., min_length=1)
    kind: Literal["image", "sfx", "voice", "music"] = "image"
    path: str = ""
    status: Literal["missing", "draft", "final"] = "missing"
    notes: str = ""


class PackAssetPatch(BaseModel):
    title: str | None = None
    kind: Literal["image", "sfx", "voice", "music"] | None = None
    path: str | None = None
    status: Literal["missing", "draft", "final"] | None = None
    notes: str | None = None


class PromptPackRequest(BaseModel):
    project: str | None = None
    asset_id: str | None = None
    asset_kind: Literal["image", "sfx", "voice", "music"] = "image"
    idea: str = Field(..., min_length=1)
    reference_ids: list[int] = Field(default_factory=list)


@app.on_event("startup")
def _startup() -> None:
    init_db(DB_PATH)


@app.get("/api/stats")
def api_stats() -> dict[str, Any]:
    stats = get_stats(DB_PATH)
    stats["projects_dir"] = str(PROJECTS_DIR)
    stats["index_status"] = dict(_index_state)
    return stats


@app.get("/api/search")
def api_search(
    q: str = Query(default="", description="Full-text search query"),
    art_type: str = Query(default="", description="Filter by art_type"),
    license: str = Query(default="", description="Filter by exact license name"),
    source_repo: str = Query(default="", description="Filter by Hugging Face source repo"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=24, ge=1, le=100),
) -> dict[str, Any]:
    return search_assets(
        q=q,
        art_type=art_type,
        license_name=license,
        source_repo=source_repo,
        page=page,
        limit=limit,
        db_path=DB_PATH,
    )


@app.get("/api/assets/{asset_id}")
def api_asset_detail(asset_id: int) -> dict[str, Any]:
    asset = get_asset(asset_id, DB_PATH)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    return asset


@app.get("/api/index/status")
def api_index_status() -> dict[str, Any]:
    return dict(_index_state)


@app.post("/api/index")
def api_trigger_index(payload: IndexRequest | None = None) -> dict[str, Any]:
    req = payload or IndexRequest()
    if not _index_lock.acquire(blocking=False):
        return {"started": False, "status": dict(_index_state)}

    def _worker() -> None:
        try:
            _index_state.update(
                {"running": True, "message": "Starting OpenGameArt metadata sync...", "details": {}, "error": None}
            )

            def _progress(msg: str, details: dict[str, Any]) -> None:
                _index_state["message"] = msg
                _index_state["details"] = details

            stats = run_index(
                repos=req.repos,
                discover=req.discover,
                db_path=DB_PATH,
                progress=_progress,
            )
            _index_state.update(
                {
                    "running": False,
                    "message": f"Indexed {stats['total_assets']:,} assets across {len(stats['repos'])} repo(s).",
                    "details": {"total_assets": stats["total_assets"], "repos": stats["repos"]},
                    "error": None,
                }
            )
        except Exception as exc:
            _index_state.update(
                {"running": False, "message": "Indexing failed", "error": str(exc)}
            )
        finally:
            _index_lock.release()

    threading.Thread(target=_worker, daemon=True).start()
    return {"started": True, "status": dict(_index_state)}


@app.get("/api/projects")
def api_list_projects() -> dict[str, Any]:
    return {"projects_dir": str(PROJECTS_DIR), "projects": list_projects(PROJECTS_DIR)}


@app.get("/api/projects/{name}/packs")
def api_list_packs(name: str) -> dict[str, Any]:
    try:
        return {"project": name, "packs": list_packs(name, PROJECTS_DIR)}
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/projects/{name}/packs/{pack_id}/assets")
def api_list_pack_assets(name: str, pack_id: str) -> dict[str, Any]:
    try:
        return list_pack_assets(name, pack_id, PROJECTS_DIR)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/projects/{name}/packs/{pack_id}/assets")
def api_upsert_pack_asset(name: str, pack_id: str, payload: PackAssetPayload) -> dict[str, Any]:
    try:
        return upsert_pack_asset(name, pack_id, payload.model_dump(), PROJECTS_DIR)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.patch("/api/projects/{name}/packs/{pack_id}/assets/{asset_id:path}")
def api_patch_pack_asset(name: str, pack_id: str, asset_id: str, payload: PackAssetPatch) -> dict[str, Any]:
    try:
        data = {k: v for k, v in payload.model_dump().items() if v is not None}
        data["id"] = asset_id
        return upsert_pack_asset(name, pack_id, data, PROJECTS_DIR)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.delete("/api/projects/{name}/packs/{pack_id}/assets/{asset_id:path}")
def api_delete_pack_asset(name: str, pack_id: str, asset_id: str) -> dict[str, Any]:
    try:
        return delete_pack_asset(name, pack_id, asset_id, PROJECTS_DIR)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/projects/{name}/context")
def api_get_project_context(name: str) -> dict[str, Any]:
    try:
        return load_project_context(name, PROJECTS_DIR)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.put("/api/projects/{name}/context")
def api_put_project_context(name: str, payload: ProjectContextPayload) -> dict[str, Any]:
    try:
        return save_project_context(name, payload.model_dump(), PROJECTS_DIR)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/prompt-pack")
def api_prompt_pack(payload: PromptPackRequest) -> dict[str, Any]:
    ctx: dict[str, Any] = {}
    if payload.project:
        try:
            ctx = load_project_context(payload.project, PROJECTS_DIR)
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    refs: list[dict[str, Any]] = []
    for aid in payload.reference_ids:
        asset = get_asset(aid, DB_PATH)
        if asset:
            refs.append(asset)

    return build_prompt_pack(
        asset_kind=payload.asset_kind,
        idea=payload.idea,
        context=ctx,
        references=refs,
        asset_id=payload.asset_id,
    )


# Serve Next.js static export (web/out) when built, otherwise fallback to app/static
if (WEB_OUT_DIR / "index.html").is_file():
    app.mount("/", StaticFiles(directory=str(WEB_OUT_DIR), html=True), name="web")
elif FALLBACK_STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(FALLBACK_STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def index_page() -> FileResponse:
        return FileResponse(FALLBACK_STATIC_DIR / "index.html")
