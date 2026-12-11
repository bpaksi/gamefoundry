from __future__ import annotations

from typing import Any

from fastapi import FastAPI

from src.api.art import router as art_router
from src.api.v1 import router as v1_router
from src.config import Settings, load_settings
from src.gameart import check_gameart_health
from src.model.client import ModelHostClient


def _check_gameart(settings: Settings) -> dict[str, Any]:
    return check_gameart_health(settings)


def create_app(
    settings: Settings | None = None,
    *,
    model_client: ModelHostClient | None = None,
) -> FastAPI:
    app = FastAPI(
        title="Gamefoundry",
        version="0.1.0",
        description="Game-agnostic concept research, GameArt search, and local model-host API/MCP.",
    )
    cfg = settings or load_settings()
    app.state.settings = cfg
    app.state.model_client = model_client or ModelHostClient.from_settings(cfg)
    app.include_router(art_router)
    app.include_router(v1_router)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        current_cfg: Settings = app.state.settings
        current_model_client: ModelHostClient = app.state.model_client
        return {
            "ok": True,
            "service": "gamefoundry",
            "gameart": _check_gameart(current_cfg),
            "modelHost": await current_model_client.check_health(),
        }

    return app


app = create_app()
