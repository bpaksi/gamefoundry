from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from src.config import Settings

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "1"

SCHEMA_SQL = """
CREATE TABLE reference_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    collection TEXT NOT NULL,
    rel_path TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    modality TEXT NOT NULL,
    media_type TEXT NOT NULL,
    ext TEXT NOT NULL,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    mtime REAL NOT NULL DEFAULT 0,
    tags_json TEXT NOT NULL DEFAULT '[]',
    tags_text TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    content_text TEXT NOT NULL DEFAULT '',
    page_count INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX idx_reference_items_collection ON reference_items(collection);
CREATE INDEX idx_reference_items_modality ON reference_items(modality);

CREATE TABLE reference_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL,
    chunk_index INTEGER NOT NULL,
    section TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    tags_text TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (item_id) REFERENCES reference_items(id) ON DELETE CASCADE
);

CREATE INDEX idx_reference_chunks_item_id ON reference_chunks(item_id);

CREATE VIRTUAL TABLE reference_chunks_fts USING fts5(
    title,
    section,
    tags_text,
    body,
    content='reference_chunks',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TABLE index_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class ReferencesError(Exception):
    """Base error for Reference Library operations."""


class ReferencesUnavailableError(ReferencesError):
    """Raised when references.db is missing or unreadable."""


class ReferenceNotFoundError(ReferencesError):
    """Raised when a requested reference item or file does not exist."""


class InvalidReferencePathError(ReferencesError):
    """Raised when a requested reference file path is invalid or attempts path traversal."""


def get_references_dir(settings: Settings) -> Path:
    return settings.references_dir or (settings.data_dir / "references")


def get_references_db_path(settings: Settings) -> Path:
    return settings.references_db_path or (settings.data_dir / "references.db")


@contextmanager
def open_readonly_references_db(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Open references.db in read-only mode with sqlite3.Row factory."""
    if not db_path.is_file():
        raise ReferencesUnavailableError("references.db not found")

    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
    except sqlite3.Error as exc:
        logger.error("Failed opening %s: %s", db_path, exc)
        raise ReferencesUnavailableError(str(exc)) from exc

    try:
        yield conn
    except sqlite3.Error as exc:
        logger.error("Failed querying %s: %s", db_path, exc)
        raise ReferencesUnavailableError(str(exc)) from exc
    finally:
        conn.close()


def check_references_health(settings: Settings) -> dict[str, Any]:
    """Check references.db availability and collection/item counts for /health."""
    ref_dir = get_references_dir(settings)
    db_path = get_references_db_path(settings)
    if not db_path.is_file():
        return {
            "ready": False,
            "dbPath": str(db_path),
            "referencesDir": str(ref_dir),
            "itemsCount": 0,
            "chunksCount": 0,
            "collectionsCount": 0,
            "reason": "references.db not found",
        }

    try:
        with open_readonly_references_db(db_path) as conn:
            items_row = conn.execute("SELECT COUNT(*) FROM reference_items").fetchone()
            chunks_row = conn.execute("SELECT COUNT(*) FROM reference_chunks").fetchone()
            col_row = conn.execute(
                "SELECT COUNT(DISTINCT collection) FROM reference_items"
            ).fetchone()
            from src.references.indexer import references_index_is_stale

            stale = references_index_is_stale(settings)
            return {
                "ready": True,
                "dbPath": str(db_path),
                "referencesDir": str(ref_dir),
                "itemsCount": int(items_row[0]) if items_row else 0,
                "chunksCount": int(chunks_row[0]) if chunks_row else 0,
                "collectionsCount": int(col_row[0]) if col_row else 0,
                "stale": stale,
            }
    except ReferencesUnavailableError as exc:
        return {
            "ready": False,
            "dbPath": str(db_path),
            "referencesDir": str(ref_dir),
            "itemsCount": 0,
            "chunksCount": 0,
            "collectionsCount": 0,
            "reason": str(exc),
        }
