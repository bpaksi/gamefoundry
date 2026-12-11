from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from src.model.client import ModelHostClient, ModelHostError

router = APIRouter(prefix="/v1", tags=["model-host"])


class ChatCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str = Field(..., min_length=1)
    messages: list[dict[str, Any]] = Field(..., min_length=1)
    stream: bool = False


def _get_model_client(request: Request) -> ModelHostClient:
    client: ModelHostClient = request.app.state.model_client
    return client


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
    payload = body.model_dump(exclude_unset=True)
    try:
        if body.stream:
            stream_iter = await client.open_chat_completions_stream(payload)
            return StreamingResponse(stream_iter, media_type="text/event-stream")
        result = await client.chat_completions(payload)
    except ModelHostError as exc:
        return JSONResponse(status_code=exc.status_code, content=exc.to_openai_error())
    return JSONResponse(status_code=200, content=result)
