from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class ConceptError(Exception):
    """Base error for Concept Session operations."""


class ConceptNotFoundError(ConceptError):
    """Raised when a requested concept session does not exist."""


class ConceptValidationError(ConceptError):
    """Raised when a concept request has invalid input."""


def validate_session_id(session_id: str) -> str:
    cleaned = session_id.strip()
    if not cleaned or not _SESSION_ID_RE.match(cleaned):
        raise ConceptValidationError(f"Invalid concept session id: {session_id!r}")
    return cleaned


class ConceptStore:
    """File-backed JSON store for concept sessions under DATA_DIR/concepts."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir.resolve()

    def _session_path(self, session_id: str) -> Path:
        safe_id = validate_session_id(session_id)
        candidate = (self.root_dir / f"{safe_id}.json").resolve()
        if candidate.parent != self.root_dir:
            raise ConceptValidationError(f"Invalid concept session id: {session_id!r}")
        return candidate

    def save(self, session: dict[str, Any]) -> dict[str, Any]:
        session_id = str(session.get("id") or "")
        path = self._session_path(session_id)
        self.root_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(session, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp_path.replace(path)
        return session

    def load(self, session_id: str) -> dict[str, Any]:
        path = self._session_path(session_id)
        if not path.is_file():
            raise ConceptNotFoundError(f"Concept session {session_id!r} not found")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ConceptError(f"Failed reading concept session {session_id!r}: {exc}") from exc
        if not isinstance(data, dict):
            raise ConceptError(f"Corrupt concept session payload for {session_id!r}")
        return data

    def list_sessions(self) -> list[dict[str, Any]]:
        if not self.root_dir.is_dir():
            return []
        sessions: list[dict[str, Any]] = []
        for path in sorted(self.root_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(data, dict) and isinstance(data.get("id"), str):
                sessions.append(
                    {
                        "id": data["id"],
                        "initialPrompt": data.get("initialPrompt", ""),
                        "subject": (data.get("brief") or {}).get("subject", ""),
                        "turnCount": len(data.get("turns") or []),
                        "pinnedCount": len(data.get("pinnedIds") or []),
                        "rejectedCount": len(data.get("rejectedIds") or []),
                        "createdAt": data.get("createdAt", ""),
                        "updatedAt": data.get("updatedAt", ""),
                    }
                )
        sessions.sort(key=lambda item: str(item.get("updatedAt") or ""), reverse=True)
        return sessions
