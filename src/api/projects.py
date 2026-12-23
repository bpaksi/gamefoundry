from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from src.config import Settings
from src.gameart.db import DatabaseUnavailableError
from src.model.client import ModelHostClient
from src.projects import (
    ProjectError,
    ProjectNotFoundError,
    ProjectStore,
    ProjectValidationError,
    add_collection,
    add_moodboard,
    create_project,
    critique_project,
    get_project,
    list_projects,
    research,
    update_art_direction,
    update_project,
)

router = APIRouter(tags=["projects"])


class CreateProjectRequest(BaseModel):
    name: str = Field(..., min_length=1)
    summary: str = ""
    artDirection: dict[str, Any] | None = None


class UpdateProjectRequest(BaseModel):
    name: str | None = None


class ArtDirectionRequest(BaseModel):
    summary: str | None = None
    palette: list[str] | None = None
    styleNotes: list[str] | None = None
    characterConsistency: list[str] | None = None
    environmentConsistency: list[str] | None = None
    negativeNotes: list[str] | None = None
    audioDirection: list[str] | None = None


class CollectionRequest(BaseModel):
    name: str = Field(..., min_length=1)
    notes: str = ""
    referenceIds: list[int] = Field(default_factory=list)
    assetIds: list[int] = Field(default_factory=list)


class MoodboardItem(BaseModel):
    kind: str
    id: int
    note: str = ""


class MoodboardRequest(BaseModel):
    name: str = Field(..., min_length=1)
    notes: str = ""
    items: list[MoodboardItem] = Field(default_factory=list)


class ResearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    collection: str | None = None
    projectId: str | None = None
    limit: int = Field(default=8, ge=1, le=20)


class CritiqueRequest(BaseModel):
    subject: str = Field(..., min_length=1)
    notes: str = ""


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _store(request: Request) -> ProjectStore:
    return request.app.state.project_store


def _model(request: Request) -> ModelHostClient | None:
    return getattr(request.app.state, "model_client", None)


def _handle_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ProjectNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, ProjectValidationError):
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    if isinstance(exc, DatabaseUnavailableError):
        return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    if isinstance(exc, ProjectError):
        return HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))
    return HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))


@router.get("/api/projects")
def get_projects(request: Request) -> dict[str, Any]:
    items = list_projects(_store(request))
    return {"items": items, "total": len(items)}


@router.post("/api/projects", status_code=status.HTTP_201_CREATED)
def post_project(payload: CreateProjectRequest, request: Request) -> dict[str, Any]:
    try:
        return create_project(
            _store(request),
            name=payload.name,
            summary=payload.summary,
            art_direction=payload.artDirection,
        )
    except ProjectError as exc:
        raise _handle_error(exc) from exc


@router.get("/api/projects/{project_id}")
def get_project_detail(project_id: str, request: Request) -> dict[str, Any]:
    try:
        return get_project(_store(request), project_id)
    except ProjectError as exc:
        raise _handle_error(exc) from exc


@router.patch("/api/projects/{project_id}")
def patch_project(
    project_id: str,
    payload: UpdateProjectRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        return update_project(_store(request), project_id, name=payload.name)
    except ProjectError as exc:
        raise _handle_error(exc) from exc


@router.put("/api/projects/{project_id}/art-direction")
def put_art_direction(
    project_id: str,
    payload: ArtDirectionRequest,
    request: Request,
) -> dict[str, Any]:
    body = payload.model_dump(exclude_unset=True)
    try:
        return update_art_direction(_store(request), project_id, body)
    except ProjectError as exc:
        raise _handle_error(exc) from exc


@router.post("/api/projects/{project_id}/collections", status_code=status.HTTP_201_CREATED)
def post_collection(
    project_id: str,
    payload: CollectionRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        return add_collection(
            _store(request),
            project_id,
            name=payload.name,
            notes=payload.notes,
            reference_ids=payload.referenceIds,
            asset_ids=payload.assetIds,
        )
    except ProjectError as exc:
        raise _handle_error(exc) from exc


@router.post("/api/projects/{project_id}/moodboards", status_code=status.HTTP_201_CREATED)
def post_moodboard(
    project_id: str,
    payload: MoodboardRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        return add_moodboard(
            _store(request),
            project_id,
            name=payload.name,
            notes=payload.notes,
            items=[item.model_dump() for item in payload.items],
        )
    except ProjectError as exc:
        raise _handle_error(exc) from exc


@router.post("/api/projects/{project_id}/critique")
async def post_critique(
    project_id: str,
    payload: CritiqueRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        return await critique_project(
            _settings(request),
            _store(request),
            _model(request),
            project_id,
            subject=payload.subject,
            notes=payload.notes,
        )
    except (ProjectError, DatabaseUnavailableError) as exc:
        raise _handle_error(exc) from exc


@router.post("/api/research")
def post_research(payload: ResearchRequest, request: Request) -> dict[str, Any]:
    project = None
    try:
        if payload.projectId:
            project = get_project(_store(request), payload.projectId)
        return research(
            _settings(request),
            query=payload.query,
            collection=payload.collection,
            project=project,
            limit=payload.limit,
        )
    except (ProjectError, DatabaseUnavailableError) as exc:
        raise _handle_error(exc) from exc
