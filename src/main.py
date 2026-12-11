from __future__ import annotations

from typing import Any

from fastapi import FastAPI

from src.api.art import router as art_router
from src.config import Settings, load_settings
from src.gameart import check_gameart_health


def _check_gameart(settings: Settings) -> dict[str, Any]:
    return check_gameart_health(settings)


def create_app(settings: Settings | None = None) -> FastAPI:
    app = FastAPI(
        title="Gamefoundry",
        version="0.1.0",
        description="Game-agnostic concept research, GameArt search, and local model-host API/MCP.",
    )
    app.state.settings = settings or load_settings()
    app.include_router(art_router)

    @app.get("/health")
    def health() -> dict[str, Any]:
        cfg: Settings = app.state.settings
        return {
            "ok": True,
            "service": "gamefoundry",
            "gameart": _check_gameart(cfg),
            "modelHost": {
                "available": False,
                "url": cfg.model_host_url,
                "reason": "model-host proxy not wired yet (see #3)",
            },
        }

    return app


app = create_app()
