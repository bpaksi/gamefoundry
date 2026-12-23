from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class ProjectError(Exception):
    """Base error for project operations."""


class ProjectNotFoundError(ProjectError):
    """Raised when a requested project does not exist."""


class ProjectValidationError(ProjectError):
    """Raised when a project request has invalid input."""


def validate_project_id(project_id: str) -> str:
    cleaned = project_id.strip()
    if not cleaned or not _PROJECT_ID_RE.match(cleaned):
        raise ProjectValidationError(f"Invalid project id: {project_id!r}")
    return cleaned


def empty_art_direction() -> dict[str, Any]:
    return {
        "summary": "",
        "palette": [],
        "styleNotes": [],
        "characterConsistency": [],
        "environmentConsistency": [],
        "negativeNotes": [],
        "audioDirection": [],
    }


class ProjectStore:
    """File-backed JSON store for game-agnostic creative projects."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir.resolve()

    def _project_path(self, project_id: str) -> Path:
        safe_id = validate_project_id(project_id)
        candidate = (self.root_dir / f"{safe_id}.json").resolve()
        if candidate.parent != self.root_dir:
            raise ProjectValidationError(f"Invalid project id: {project_id!r}")
        return candidate

    def save(self, project: dict[str, Any]) -> dict[str, Any]:
        project_id = str(project.get("id") or "")
        path = self._project_path(project_id)
        self.root_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(project, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp_path.replace(path)
        return project

    def load(self, project_id: str) -> dict[str, Any]:
        path = self._project_path(project_id)
        if not path.is_file():
            raise ProjectNotFoundError(f"Project {project_id!r} not found")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ProjectError(f"Failed reading project {project_id!r}: {exc}") from exc
        if not isinstance(data, dict):
            raise ProjectError(f"Corrupt project payload for {project_id!r}")
        return data

    def list_projects(self) -> list[dict[str, Any]]:
        if not self.root_dir.is_dir():
            return []
        projects: list[dict[str, Any]] = []
        for path in sorted(self.root_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(data, dict) and isinstance(data.get("id"), str):
                projects.append(
                    {
                        "id": data["id"],
                        "name": data.get("name", ""),
                        "summary": (data.get("artDirection") or {}).get("summary", ""),
                        "collectionCount": len(data.get("collections") or []),
                        "moodboardCount": len(data.get("moodboards") or []),
                        "createdAt": data.get("createdAt", ""),
                        "updatedAt": data.get("updatedAt", ""),
                    }
                )
        projects.sort(key=lambda item: str(item.get("updatedAt") or ""), reverse=True)
        return projects
