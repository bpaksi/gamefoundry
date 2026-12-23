from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from src.config import Settings

logger = logging.getLogger(__name__)


class GameArtError(Exception):
    """Base error for GameArt library operations."""


class DatabaseUnavailableError(GameArtError):
    """Raised when oga.db is missing or unreadable."""


class AssetNotFoundError(GameArtError):
    """Raised when a requested asset does not exist."""


class InvalidFilePathError(GameArtError):
    """Raised when a requested asset filename is invalid or attempts path traversal."""


class CachedFileNotFoundError(GameArtError):
    """Raised when an asset file is not part of the asset or not present in hf_cache."""


@contextmanager
def open_readonly_db(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Open oga.db in read-only mode with sqlite3.Row factory."""
    if not db_path.is_file():
        raise DatabaseUnavailableError("oga.db not found")

    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
    except sqlite3.Error as exc:
        logger.error("Failed opening %s: %s", db_path, exc)
        raise DatabaseUnavailableError(str(exc)) from exc

    try:
        yield conn
    except sqlite3.Error as exc:
        logger.error("Failed querying %s: %s", db_path, exc)
        raise DatabaseUnavailableError(str(exc)) from exc
    finally:
        conn.close()


def check_gameart_health(settings: Settings) -> dict[str, Any]:
    """Check oga.db availability and asset count for /health."""
    if not settings.db_path.is_file():
        return {
            "ready": False,
            "dbPath": str(settings.db_path),
            "reason": "oga.db not found",
        }

    try:
        with open_readonly_db(settings.db_path) as conn:
            row = conn.execute("SELECT COUNT(*) FROM assets").fetchone()
            count = int(row[0]) if row else 0
            from src.gameart.cache import check_media_cache

            return {
                "ready": True,
                "dbPath": str(settings.db_path),
                "assetsCount": count,
                "mediaCache": check_media_cache(settings.hf_cache_dir),
            }
    except DatabaseUnavailableError as exc:
        return {
            "ready": False,
            "dbPath": str(settings.db_path),
            "reason": str(exc),
        }
