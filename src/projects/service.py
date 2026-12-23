from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from src.config import Settings
from src.gameart.service import search_assets
from src.model.client import ModelHostClient, ModelHostError
from src.projects.store import (
    ProjectStore,
    ProjectValidationError,
    empty_art_direction,
)
from src.references import ReferencesUnavailableError, search_references


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _as_str_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _normalize_art_direction(raw: dict[str, Any] | None) -> dict[str, Any]:
    source = raw or {}
    direction = empty_art_direction()
    direction["summary"] = str(source.get("summary") or "").strip()
    for key in (
        "palette",
        "styleNotes",
        "characterConsistency",
        "environmentConsistency",
        "negativeNotes",
        "audioDirection",
    ):
        direction[key] = _as_str_list(source.get(key))
    return direction


def create_project(
    store: ProjectStore,
    *,
    name: str,
    summary: str = "",
    art_direction: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cleaned_name = name.strip()
    if not cleaned_name:
        raise ProjectValidationError("Project name must not be empty")
    now = _utc_now()
    direction = _normalize_art_direction(art_direction)
    if summary.strip() and not direction["summary"]:
        direction["summary"] = summary.strip()
    project = {
        "id": f"project-{uuid.uuid4().hex[:12]}",
        "name": cleaned_name,
        "createdAt": now,
        "updatedAt": now,
        "artDirection": direction,
        "collections": [],
        "moodboards": [],
        "researchNotes": [],
    }
    return store.save(project)


def list_projects(store: ProjectStore) -> list[dict[str, Any]]:
    return store.list_projects()


def get_project(store: ProjectStore, project_id: str) -> dict[str, Any]:
    return store.load(project_id)


def update_project(
    store: ProjectStore,
    project_id: str,
    *,
    name: str | None = None,
) -> dict[str, Any]:
    project = store.load(project_id)
    if name is not None:
        cleaned = name.strip()
        if not cleaned:
            raise ProjectValidationError("Project name must not be empty")
        project["name"] = cleaned
    project["updatedAt"] = _utc_now()
    return store.save(project)


def update_art_direction(
    store: ProjectStore,
    project_id: str,
    art_direction: dict[str, Any],
) -> dict[str, Any]:
    project = store.load(project_id)
    current = _normalize_art_direction(project.get("artDirection") or {})
    incoming = art_direction or {}
    if "summary" in incoming:
        current["summary"] = str(incoming.get("summary") or "").strip()
    for key in (
        "palette",
        "styleNotes",
        "characterConsistency",
        "environmentConsistency",
        "negativeNotes",
        "audioDirection",
    ):
        if key in incoming:
            current[key] = _as_str_list(incoming.get(key))
    project["artDirection"] = current
    project["updatedAt"] = _utc_now()
    return store.save(project)


def add_collection(
    store: ProjectStore,
    project_id: str,
    *,
    name: str,
    notes: str = "",
    reference_ids: list[int] | None = None,
    asset_ids: list[int] | None = None,
) -> dict[str, Any]:
    cleaned = name.strip()
    if not cleaned:
        raise ProjectValidationError("Collection name must not be empty")
    project = store.load(project_id)
    collection = {
        "id": f"collection-{uuid.uuid4().hex[:10]}",
        "name": cleaned,
        "notes": notes.strip(),
        "referenceIds": [int(i) for i in (reference_ids or [])],
        "assetIds": [int(i) for i in (asset_ids or [])],
        "createdAt": _utc_now(),
    }
    collections = list(project.get("collections") or [])
    collections.append(collection)
    project["collections"] = collections
    project["updatedAt"] = _utc_now()
    return store.save(project)


def add_moodboard(
    store: ProjectStore,
    project_id: str,
    *,
    name: str,
    notes: str = "",
    items: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    cleaned = name.strip()
    if not cleaned:
        raise ProjectValidationError("Mood board name must not be empty")
    normalized_items: list[dict[str, Any]] = []
    for item in items or []:
        kind = str(item.get("kind") or "").strip().lower()
        if kind not in {"reference", "asset"}:
            raise ProjectValidationError("Mood board items require kind 'reference' or 'asset'")
        if item.get("id") is None:
            raise ProjectValidationError("Mood board items require an id")
        normalized_items.append(
            {
                "kind": kind,
                "id": int(item["id"]),
                "note": str(item.get("note") or "").strip(),
            }
        )
    project = store.load(project_id)
    board = {
        "id": f"moodboard-{uuid.uuid4().hex[:10]}",
        "name": cleaned,
        "notes": notes.strip(),
        "items": normalized_items,
        "createdAt": _utc_now(),
    }
    boards = list(project.get("moodboards") or [])
    boards.append(board)
    project["moodboards"] = boards
    project["updatedAt"] = _utc_now()
    return store.save(project)


def research(
    settings: Settings,
    *,
    query: str,
    collection: str | None = None,
    project: dict[str, Any] | None = None,
    limit: int = 8,
) -> dict[str, Any]:
    cleaned = query.strip()
    if not cleaned:
        raise ProjectValidationError("Research query must not be empty")
    clamped = max(1, min(limit, 20))
    citations: list[dict[str, Any]] = []
    reference_items: list[dict[str, Any]] = []
    try:
        ref_result = search_references(
            settings,
            q=cleaned,
            collection=collection,
            limit=clamped,
            offset=0,
        )
        reference_items = list(ref_result.get("items") or [])
    except ReferencesUnavailableError:
        reference_items = []

    for item in reference_items:
        citations.append(
            {
                "kind": "reference",
                "id": item.get("id"),
                "collection": item.get("collection"),
                "path": item.get("path"),
                "title": item.get("title"),
                "section": item.get("matchedSection"),
                "snippet": item.get("snippet") or item.get("summary"),
                "streamUrl": item.get("streamUrl"),
            }
        )

    art_result = search_assets(settings, q=cleaned, limit=min(clamped, 8), offset=0)
    art_items = list(art_result.get("items") or [])
    for item in art_items:
        citations.append(
            {
                "kind": "gameart",
                "id": item.get("id"),
                "title": item.get("title"),
                "modality": item.get("modality"),
                "licenses": item.get("licenses"),
                "attribution": (item.get("attribution") or {}).get("creditLine"),
                "previewUrls": item.get("previewUrls") or [],
                "cached": bool((item.get("cacheStatus") or {}).get("cachedFilesCount")),
            }
        )

    direction = (project or {}).get("artDirection") if project else None
    return {
        "query": cleaned,
        "projectId": (project or {}).get("id"),
        "artDirection": direction,
        "references": reference_items,
        "gameart": art_items,
        "citations": citations,
        "explainability": {
            "method": "fts5-bm25",
            "groundedIn": ["references.db", "oga.db"],
            "modelUsed": False,
            "note": (
                "Results are ranked local matches with source citations. "
                "No generative model was required for this retrieval."
            ),
        },
    }


def _heuristic_critique(
    *,
    subject: str,
    notes: str,
    art_direction: dict[str, Any],
    citations: list[dict[str, Any]],
) -> dict[str, Any]:
    findings: list[str] = []
    recommendations: list[str] = []
    palette = art_direction.get("palette") or []
    characters = art_direction.get("characterConsistency") or []
    environments = art_direction.get("environmentConsistency") or []
    negatives = art_direction.get("negativeNotes") or []

    if art_direction.get("summary"):
        findings.append(f"Project art direction: {art_direction['summary']}")
    else:
        recommendations.append("Record a project art-direction summary before production.")

    subject_l = subject.lower()
    missing_palette = [color for color in palette if color.lower() not in subject_l]
    if palette and missing_palette:
        findings.append(
            "Subject does not mention palette anchors: " + ", ".join(missing_palette[:6])
        )
        recommendations.append("Decide whether the concept should carry the project palette.")

    if characters:
        findings.append("Character consistency constraints: " + "; ".join(characters[:4]))
    if environments:
        findings.append("Environment consistency constraints: " + "; ".join(environments[:4]))
    if negatives:
        recommendations.append("Avoid: " + "; ".join(negatives[:4]))
    if notes.strip():
        findings.append(f"Designer notes: {notes.strip()}")
    if citations:
        findings.append(f"{len(citations)} cited local sources were retrieved for this critique.")
    else:
        recommendations.append("Add local references or GameArt matches to ground the critique.")

    if not recommendations:
        recommendations.append("Pin the strongest cited references and refine the concept brief.")

    return {
        "summary": f"Heuristic critique for '{subject}'.",
        "findings": findings,
        "recommendations": recommendations,
        "consistency": {
            "character": characters,
            "environment": environments,
            "palette": palette,
        },
    }


async def critique_project(
    settings: Settings,
    store: ProjectStore,
    model_client: ModelHostClient | None,
    project_id: str,
    *,
    subject: str,
    notes: str = "",
) -> dict[str, Any]:
    cleaned = subject.strip()
    if not cleaned:
        raise ProjectValidationError("Critique subject must not be empty")
    project = store.load(project_id)
    research_result = research(
        settings,
        query=cleaned,
        project=project,
        limit=6,
    )
    art_direction = _normalize_art_direction(project.get("artDirection") or {})
    fallback = _heuristic_critique(
        subject=cleaned,
        notes=notes,
        art_direction=art_direction,
        citations=research_result["citations"],
    )
    payload = {
        "projectId": project_id,
        "subject": cleaned,
        "notes": notes,
        "artDirection": art_direction,
        "citations": research_result["citations"],
        "critique": fallback,
        "modelUsed": False,
        "fallbackReason": "Model host unavailable; used deterministic critique",
    }
    if model_client is None:
        return payload

    prompt = {
        "subject": cleaned,
        "notes": notes,
        "artDirection": art_direction,
        "citations": research_result["citations"][:8],
        "instruction": (
            "Return JSON with keys summary, findings (string[]), recommendations (string[]), "
            "and consistency (object). Cite sources by path or asset id. Do not invent facts."
        ),
    }
    try:
        response = await model_client.chat_completions(
            {
                "model": "gameart-critique",
                "messages": [
                    {
                        "role": "user",
                        "content": json.dumps(prompt, ensure_ascii=False),
                    }
                ],
            }
        )
        content = (
            ((response.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        )
        parsed = json.loads(content) if isinstance(content, str) else None
        if isinstance(parsed, dict) and parsed.get("summary"):
            payload["critique"] = {
                "summary": str(parsed.get("summary") or fallback["summary"]),
                "findings": _as_str_list(parsed.get("findings")) or fallback["findings"],
                "recommendations": _as_str_list(parsed.get("recommendations"))
                or fallback["recommendations"],
                "consistency": parsed.get("consistency") or fallback["consistency"],
            }
            payload["modelUsed"] = True
            payload["fallbackReason"] = None
            return payload
        payload["fallbackReason"] = "Model critique was not valid JSON; used heuristic critique"
        return payload
    except (ModelHostError, json.JSONDecodeError, TypeError, ValueError) as exc:
        payload["fallbackReason"] = str(exc)
        return payload
