from __future__ import annotations

import logging
import sqlite3
from typing import Any

from fastapi import FastAPI

from src.config import Settings, load_settings

logger = logging.getLogger(__name__)


def _check_gameart(settings: Settings) -> dict[str, Any]:
    if not settings.db_path.is_file():
        return {
            "ready": False,
            "dbPath": str(settings.db_path),
            "reason": "oga.db not found",
        }
    try:
        conn = sqlite3.connect(f"file:{settings.db_path}?mode=ro", uri=True)
        try:
            row = conn.execute("SELECT COUNT(*) FROM assets").fetchone()
            count = int(row[0]) if row else 0
            return {
                "ready": True,
                "dbPath": str(settings.db_path),
                "assetsCount": count,
            }
        finally:
            conn.close()
    except sqlite3.Error as exc:
        logger.error("Failed reading %s: %s", settings.db_path, exc)
        return {
            "ready": False,
            "dbPath": str(settings.db_path),
            "reason": str(exc),
        }


def create_app(settings: Settings | None = None) -> FastAPI:
    app = FastAPI(
        title="Gamefoundry",
        version="0.1.0",
        description="Game-agnostic concept research, GameArt search, and local model-host API/MCP.",
    )
    app.state.settings = settings or load_settings()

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
