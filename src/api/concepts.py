from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from src.concept import (
    ConceptError,
    ConceptNotFoundError,
    ConceptStore,
    ConceptValidationError,
    export_sample,
    get_concept,
    list_concepts,
    refine_concept,
    start_concept,
    update_references,
)
from src.config import Settings
from src.gameart.db import AssetNotFoundError, DatabaseUnavailableError
from src.model.client import ModelHostClient

router = APIRouter(prefix="/api/concepts", tags=["concepts"])


class StartConceptRequest(BaseModel):
    prompt: str = Field(..., min_length=1, description="Plain-English concept description")
    limit: int = Field(default=12, ge=1, le=50)
    license: str | None = Field(default=None)
    type: str | None = Field(default=None)


class RefineConceptRequest(BaseModel):
    feedback: str = Field(..., min_length=1, description="Plain-English refinement turn")
    limit: int = Field(default=12, ge=1, le=50)
    license: str | None = Field(default=None)
    type: str | None = Field(default=None)


class UpdateReferencesRequest(BaseModel):
    pin: list[int] = Field(default_factory=list)
    reject: list[int] = Field(default_factory=list)
    unpin: list[int] = Field(default_factory=list)
    unreject: list[int] = Field(default_factory=list)
    assetId: int | None = Field(default=None)
    action: Literal["pin", "reject", "unpin", "unreject"] | None = Field(default=None)


def _get_settings(request: Request) -> Settings:
    return request.app.state.settings


def _get_store(request: Request) -> ConceptStore:
    return request.app.state.concept_store


def _get_model_client(request: Request) -> ModelHostClient | None:
    return getattr(request.app.state, "model_client", None)


def _handle_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ConceptNotFoundError | AssetNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, ConceptValidationError):
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    if isinstance(exc, DatabaseUnavailableError):
        return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    if isinstance(exc, ConceptError):
        return HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))
    return HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))


@router.get("")
def get_concepts_list(request: Request) -> dict[str, Any]:
    sessions = list_concepts(_get_store(request))
    return {"items": sessions, "total": len(sessions)}


@router.post("", status_code=status.HTTP_201_CREATED)
async def post_start_concept(
    payload: StartConceptRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        return await start_concept(
            _get_settings(request),
            _get_store(request),
            _get_model_client(request),
            prompt=payload.prompt,
            limit=payload.limit,
            license_filter=payload.license,
            art_type=payload.type,
        )
    except (ConceptError, DatabaseUnavailableError, AssetNotFoundError) as exc:
        raise _handle_error(exc) from exc


@router.get("/{session_id}")
def get_concept_detail(session_id: str, request: Request) -> dict[str, Any]:
    try:
        return get_concept(_get_store(request), session_id)
    except ConceptError as exc:
        raise _handle_error(exc) from exc


@router.post("/{session_id}/refine")
async def post_refine_concept(
    session_id: str,
    payload: RefineConceptRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        return await refine_concept(
            _get_settings(request),
            _get_store(request),
            _get_model_client(request),
            session_id,
            feedback=payload.feedback,
            limit=payload.limit,
            license_filter=payload.license,
            art_type=payload.type,
        )
    except (ConceptError, DatabaseUnavailableError, AssetNotFoundError) as exc:
        raise _handle_error(exc) from exc


@router.post("/{session_id}/references")
def post_update_references(
    session_id: str,
    payload: UpdateReferencesRequest,
    request: Request,
) -> dict[str, Any]:
    pin = list(payload.pin)
    reject = list(payload.reject)
    unpin = list(payload.unpin)
    unreject = list(payload.unreject)

    if payload.assetId is not None and payload.action is not None:
        if payload.action == "pin":
            pin.append(payload.assetId)
        elif payload.action == "reject":
            reject.append(payload.assetId)
        elif payload.action == "unpin":
            unpin.append(payload.assetId)
        elif payload.action == "unreject":
            unreject.append(payload.assetId)
    elif payload.assetId is not None or payload.action is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Both 'assetId' and 'action' must be provided together",
        )

    try:
        return update_references(
            _get_settings(request),
            _get_store(request),
            session_id,
            pin=pin,
            reject=reject,
            unpin=unpin,
            unreject=unreject,
        )
    except (ConceptError, DatabaseUnavailableError, AssetNotFoundError) as exc:
        raise _handle_error(exc) from exc


@router.get("/{session_id}/sample")
async def get_concept_sample(session_id: str, request: Request) -> dict[str, Any]:
    try:
        return await export_sample(
            _get_settings(request),
            _get_store(request),
            _get_model_client(request),
            session_id,
        )
    except (ConceptError, DatabaseUnavailableError, AssetNotFoundError) as exc:
        raise _handle_error(exc) from exc
