from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from src.ops import build_capabilities, build_diagnostics, optional_parts
from src.providers import list_providers

router = APIRouter(tags=["system"])


@router.get("/api/capabilities")
async def get_capabilities(request: Request) -> dict[str, Any]:
    model_host = await request.app.state.model_client.check_health()
    state = request.app.state
    return build_capabilities(state.settings, model_host, optional_parts(state))


@router.get("/api/diagnostics")
async def get_diagnostics(request: Request) -> dict[str, Any]:
    model_host = await request.app.state.model_client.check_health()
    state = request.app.state
    return build_diagnostics(state.settings, model_host, optional_parts(state))


@router.get("/api/providers")
async def get_providers(request: Request) -> dict[str, Any]:
    model_host = await request.app.state.model_client.check_health()
    return list_providers(
        request.app.state.settings,
        model_host_available=bool(model_host.get("available")),
    )
