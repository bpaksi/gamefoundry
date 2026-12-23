from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from src.config import Settings
from src.model.client import ModelHostClient, ModelHostError
from src.model.reference_grounding import inject_reference_context, run_reference_tool_chat

router = APIRouter(prefix="/v1", tags=["model-host"])

_EXTENSION_FIELDS: frozenset[str] = frozenset(
    {
        "use_references",
        "reference_collection",
        "reference_limit",
        "enable_reference_tools",
    }
)


class ChatCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str = Field(..., min_length=1)
    messages: list[dict[str, Any]] = Field(..., min_length=1)
    stream: bool = False
    use_references: bool | None = None
    reference_collection: str | None = None
    reference_limit: int = Field(default=5, ge=1, le=12)
    enable_reference_tools: bool = False


def _get_model_client(request: Request) -> ModelHostClient:
    client: ModelHostClient = request.app.state.model_client
    return client


def _get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


@router.get("/models")
async def list_models(request: Request) -> Response:
    client = _get_model_client(request)
    try:
        data = await client.list_models()
    except ModelHostError as exc:
        return JSONResponse(status_code=exc.status_code, content=exc.to_openai_error())
    return JSONResponse(status_code=200, content=data)


@router.post("/chat/completions")
async def chat_completions(body: ChatCompletionRequest, request: Request) -> Response:
    client = _get_model_client(request)
    settings = _get_settings(request)

    raw_payload = body.model_dump(exclude_unset=True)
    payload = {k: v for k, v in raw_payload.items() if k not in _EXTENSION_FIELDS}

    should_inject_refs = (
        body.use_references
        if body.use_references is not None
        else (body.model == "gameart-research")
    )
    matched_refs: list[dict[str, Any]] = []
    if should_inject_refs:
        payload, matched_refs = inject_reference_context(
            settings,
            payload,
            collection=body.reference_collection,
            limit=body.reference_limit,
        )

    try:
        if body.stream:
            stream_iter = await client.open_chat_completions_stream(payload)
            return StreamingResponse(stream_iter, media_type="text/event-stream")

        if body.enable_reference_tools:
            result, tool_trace = await run_reference_tool_chat(
                client,
                settings,
                payload,
                collection=body.reference_collection,
            )
            result = dict(result)
            result["gamefoundry_references"] = {
                "injected": [
                    {
                        "id": r["id"],
                        "collection": r["collection"],
                        "path": r["path"],
                        "title": r["title"],
                        "modality": r["modality"],
                        "matchedSection": r.get("matchedSection"),
                    }
                    for r in matched_refs
                ],
                "toolCalls": tool_trace,
            }
            return JSONResponse(status_code=200, content=result)

        result = await client.chat_completions(payload)
    except ModelHostError as exc:
        return JSONResponse(status_code=exc.status_code, content=exc.to_openai_error())

    if matched_refs:
        result = dict(result)
        result["gamefoundry_references"] = {
            "injected": [
                {
                    "id": r["id"],
                    "collection": r["collection"],
                    "path": r["path"],
                    "title": r["title"],
                    "modality": r["modality"],
                    "matchedSection": r.get("matchedSection"),
                }
                for r in matched_refs
            ],
            "toolCalls": [],
        }

    return JSONResponse(status_code=200, content=result)
