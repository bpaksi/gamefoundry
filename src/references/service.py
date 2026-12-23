from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote

from src.config import Settings
from src.references.db import (
    InvalidReferencePathError,
    ReferenceNotFoundError,
    ReferencesUnavailableError,
    get_references_db_path,
    get_references_dir,
    open_readonly_references_db,
)
from src.references.indexer import (
    ensure_references_index,
    guess_reference_media_type,
    rebuild_references_index,
)

MODALITY_FILTER_ALIASES: dict[str, tuple[str, ...]] = {
    "document": ("document",),
    "documents": ("document",),
    "doc": ("document",),
    "docs": ("document",),
    "text": ("document", "table"),
    "table": ("table",),
    "tables": ("table",),
    "csv": ("table",),
    "image": ("image",),
    "images": ("image",),
    "art": ("image",),
    "sfx": ("sfx",),
    "sound": ("sfx", "audio"),
    "sounds": ("sfx", "audio"),
    "audio": ("audio", "sfx"),
    "music": ("audio",),
}

_FTS_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "the",
        "of",
        "in",
        "on",
        "to",
        "for",
        "with",
        "like",
        "and",
        "or",
        "by",
        "at",
        "from",
        "is",
        "are",
        "was",
        "were",
        "be",
        "what",
        "how",
        "does",
        "do",
        "about",
        "tell",
        "me",
        "can",
        "you",
        "show",
        "find",
    }
)

_TOKEN_RE = re.compile(r"[^\W_]+", flags=re.UNICODE)


def _split_csv(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def expand_modality_filters(raw_modality: str | None) -> list[str]:
    expanded: list[str] = []
    seen: set[str] = set()
    for token in _split_csv(raw_modality):
        key = token.lower()
        targets = MODALITY_FILTER_ALIASES.get(key, (key,))
        for target in targets:
            if target not in seen:
                seen.add(target)
                expanded.append(target)
    return expanded


def build_reference_fts_query(raw_query: str | None) -> str | None:
    """Sanitize a user query into a safe FTS5 MATCH expression with prefix matching."""
    if not raw_query or not raw_query.strip():
        return None

    tokens = [tok.lower() for tok in _TOKEN_RE.findall(raw_query)]
    if not tokens:
        return None

    meaningful = [tok for tok in tokens if tok not in _FTS_STOPWORDS]
    selected = meaningful if meaningful else tokens

    deduped: list[str] = []
    seen: set[str] = set()
    for tok in selected:
        if tok not in seen:
            seen.add(tok)
            deduped.append(tok)

    # Cap token count to keep FTS5 queries fast and focused even for long conversational prompts.
    return " OR ".join(f'"{tok}"*' for tok in deduped[:16])


def _parse_tags(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return [str(t) for t in parsed if isinstance(t, str) and t.strip()]


def _serialize_item(
    row: sqlite3.Row,
    *,
    section: str | None = None,
    snippet: str | None = None,
    score: float | None = None,
) -> dict[str, Any]:
    rel_path = str(row["rel_path"])
    item: dict[str, Any] = {
        "id": int(row["id"]),
        "collection": str(row["collection"]),
        "path": rel_path,
        "title": str(row["title"]),
        "modality": str(row["modality"]),
        "mediaType": str(row["media_type"]),
        "ext": str(row["ext"]),
        "sizeBytes": int(row["size_bytes"]),
        "pageCount": int(row["page_count"]),
        "tags": _parse_tags(row["tags_json"]),
        "summary": str(row["summary"]),
        "streamUrl": f"/api/references/files/{quote(rel_path, safe='/')}",
    }
    if section is not None:
        item["matchedSection"] = section
    if snippet is not None:
        item["snippet"] = snippet
    if score is not None:
        item["score"] = round(float(score), 4)
    return item


def validate_reference_rel_path(rel_path: str) -> str:
    """Validate and normalize a relative POSIX path under references_dir."""
    if not rel_path or "\x00" in rel_path or "\\" in rel_path:
        raise InvalidReferencePathError("Invalid reference path")
    if rel_path.startswith("/"):
        raise InvalidReferencePathError("Reference path must be relative")

    posix = PurePosixPath(rel_path)
    parts = posix.parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise InvalidReferencePathError("Reference path contains disallowed segments")

    return "/".join(parts)


def reindex_references(settings: Settings) -> dict[str, Any]:
    """Explicitly rebuild references.db from settings.references_dir."""
    return rebuild_references_index(settings)


def list_collections(settings: Settings) -> dict[str, Any]:
    """List indexed reference collections with file counts and modality breakdown."""
    if not ensure_references_index(settings):
        return {
            "ready": False,
            "totalItems": 0,
            "totalChunks": 0,
            "collections": [],
        }

    db_path = get_references_db_path(settings)
    with open_readonly_references_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT collection, modality, COUNT(*) AS cnt, SUM(size_bytes) AS total_bytes
            FROM reference_items
            GROUP BY collection, modality
            ORDER BY collection ASC, modality ASC
            """
        ).fetchall()
        chunks_row = conn.execute("SELECT COUNT(*) FROM reference_chunks").fetchone()
        meta_rows = conn.execute("SELECT key, value FROM index_meta").fetchall()

    meta = {str(r["key"]): str(r["value"]) for r in meta_rows}
    by_col: dict[str, dict[str, Any]] = {}
    total_items = 0
    for row in rows:
        col = str(row["collection"])
        mod = str(row["modality"])
        cnt = int(row["cnt"])
        size_bytes = int(row["total_bytes"] or 0)
        total_items += cnt
        entry = by_col.setdefault(
            col,
            {
                "name": col,
                "itemsCount": 0,
                "sizeBytes": 0,
                "byModality": {},
            },
        )
        entry["itemsCount"] += cnt
        entry["sizeBytes"] += size_bytes
        entry["byModality"][mod] = cnt

    return {
        "ready": True,
        "builtAt": meta.get("built_at"),
        "totalItems": total_items,
        "totalChunks": int(chunks_row[0]) if chunks_row else 0,
        "collections": list(by_col.values()),
    }


def search_references(
    settings: Settings,
    *,
    q: str | None = None,
    collection: str | None = None,
    modality: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    """Full-text & media search over local references.db with BM25 ranking and snippets."""
    clamped_limit = max(1, min(limit, 100))
    clamped_offset = max(0, offset)

    if not ensure_references_index(settings):
        return {
            "query": q or "",
            "total": 0,
            "limit": clamped_limit,
            "offset": clamped_offset,
            "hasMore": False,
            "byModality": {},
            "byCollection": {},
            "items": [],
        }

    fts_query = build_reference_fts_query(q)
    collections_filter = [c.lower() for c in _split_csv(collection)]
    modality_filters = expand_modality_filters(modality)

    where_clauses: list[str] = []
    params: list[Any] = []

    if collections_filter:
        placeholders = ", ".join("?" for _ in collections_filter)
        where_clauses.append(f"LOWER(i.collection) IN ({placeholders})")
        params.extend(collections_filter)

    if modality_filters:
        placeholders = ", ".join("?" for _ in modality_filters)
        where_clauses.append(f"LOWER(i.modality) IN ({placeholders})")
        params.extend(modality_filters)

    db_path = get_references_db_path(settings)
    with open_readonly_references_db(db_path) as conn:
        if fts_query is None:
            where_sql = f" WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
            summary_rows = conn.execute(
                f"""
                SELECT i.collection, i.modality, COUNT(*) AS cnt
                FROM reference_items i{where_sql}
                GROUP BY i.collection, i.modality
                """,
                params,
            ).fetchall()

            total = 0
            by_modality: dict[str, int] = {}
            by_collection: dict[str, int] = {}
            for srow in summary_rows:
                cnt = int(srow["cnt"])
                total += cnt
                mod = str(srow["modality"])
                col = str(srow["collection"])
                by_modality[mod] = by_modality.get(mod, 0) + cnt
                by_collection[col] = by_collection.get(col, 0) + cnt

            item_rows = conn.execute(
                f"""
                SELECT i.*
                FROM reference_items i{where_sql}
                ORDER BY i.collection ASC, i.rel_path ASC
                LIMIT ? OFFSET ?
                """,
                [*params, clamped_limit, clamped_offset],
            ).fetchall()
            items = [_serialize_item(row) for row in item_rows]
        else:
            fts_where = ["reference_chunks_fts MATCH ?", *where_clauses]
            fts_params = [fts_query, *params]
            where_sql = f" WHERE {' AND '.join(fts_where)}"

            # Fetch ranked chunks and deduplicate by item_id, keeping each item's best chunk.
            chunk_rows = conn.execute(
                f"""
                SELECT
                    i.*,
                    c.section AS matched_section,
                    snippet(reference_chunks_fts, 3, '', '', '...', 48) AS fts_snippet,
                    c.body AS chunk_body,
                    bm25(reference_chunks_fts, 4.0, 2.0, 2.5, 1.0) AS rank_score
                FROM reference_chunks_fts
                JOIN reference_chunks c ON c.id = reference_chunks_fts.rowid
                JOIN reference_items i ON i.id = c.item_id
                {where_sql}
                ORDER BY rank_score ASC, i.id ASC, c.chunk_index ASC
                """,
                fts_params,
            ).fetchall()

            seen_items: set[int] = set()
            deduped: list[dict[str, Any]] = []
            by_modality = {}
            by_collection = {}

            for row in chunk_rows:
                item_id = int(row["id"])
                if item_id in seen_items:
                    continue
                seen_items.add(item_id)
                mod = str(row["modality"])
                col = str(row["collection"])
                by_modality[mod] = by_modality.get(mod, 0) + 1
                by_collection[col] = by_collection.get(col, 0) + 1

                raw_snippet = str(row["fts_snippet"] or "").strip()
                if not raw_snippet:
                    raw_snippet = str(row["chunk_body"] or "")[:300].strip()

                deduped.append(
                    _serialize_item(
                        row,
                        section=str(row["matched_section"] or ""),
                        snippet=raw_snippet,
                        score=float(row["rank_score"]),
                    )
                )

            total = len(deduped)
            items = deduped[clamped_offset : clamped_offset + clamped_limit]

    return {
        "query": q or "",
        "total": total,
        "limit": clamped_limit,
        "offset": clamped_offset,
        "hasMore": (clamped_offset + len(items)) < total,
        "byModality": by_modality,
        "byCollection": by_collection,
        "items": items,
    }


def get_reference(
    settings: Settings,
    *,
    ref_id: int | None = None,
    path: str | None = None,
    max_chars: int = 8000,
    offset_chars: int = 0,
) -> dict[str, Any]:
    """Fetch metadata, section outline, and windowed text content for a reference item."""
    if ref_id is None and not (path and path.strip()):
        raise ReferenceNotFoundError("Provide either ref_id or path")

    if not ensure_references_index(settings):
        raise ReferencesUnavailableError("references.db not found")

    clamped_max = max(200, min(max_chars, 50_000))
    clamped_offset = max(0, offset_chars)
    db_path = get_references_db_path(settings)

    with open_readonly_references_db(db_path) as conn:
        if ref_id is not None:
            row = conn.execute(
                "SELECT * FROM reference_items WHERE id = ?",
                (ref_id,),
            ).fetchone()
        else:
            norm_path = validate_reference_rel_path(str(path).strip())
            row = conn.execute(
                "SELECT * FROM reference_items WHERE rel_path = ?",
                (norm_path,),
            ).fetchone()

        if row is None:
            identifier = ref_id if ref_id is not None else path
            raise ReferenceNotFoundError(f"Reference '{identifier}' not found")

        section_rows = conn.execute(
            """
            SELECT section
            FROM reference_chunks
            WHERE item_id = ?
            ORDER BY chunk_index ASC
            """,
            (int(row["id"]),),
        ).fetchall()

    full_text = str(row["content_text"] or "")
    total_chars = len(full_text)
    sliced = full_text[clamped_offset : clamped_offset + clamped_max]
    has_more = (clamped_offset + len(sliced)) < total_chars

    sections: list[str] = []
    seen_sections: set[str] = set()
    for srow in section_rows:
        sec = str(srow["section"] or "").strip()
        if sec and sec not in seen_sections:
            seen_sections.add(sec)
            sections.append(sec)

    ref_dir = get_references_dir(settings)
    local_file = (ref_dir / str(row["rel_path"])).resolve()

    item = _serialize_item(row)
    item.update(
        {
            "localPath": str(local_file) if local_file.is_file() else None,
            "sections": sections[:100],
            "content": sliced,
            "totalChars": total_chars,
            "offsetChars": clamped_offset,
            "hasMoreText": has_more,
        }
    )
    return item


def get_reference_file(settings: Settings, rel_path: str) -> tuple[Path, str]:
    """Validate relative path under settings.references_dir and return (Path, media_type)."""
    safe_rel = validate_reference_rel_path(rel_path)
    ref_dir = get_references_dir(settings).resolve()
    candidate = (ref_dir / safe_rel).resolve()

    try:
        candidate.relative_to(ref_dir)
    except ValueError as exc:
        raise InvalidReferencePathError("Reference path escapes references directory") from exc

    if not candidate.is_file():
        raise ReferenceNotFoundError(f"Reference file '{safe_rel}' not found")

    return candidate, guess_reference_media_type(candidate)


def build_reference_context(
    settings: Settings,
    query: str,
    *,
    collection: str | None = None,
    max_results: int = 5,
    max_chars: int = 4500,
) -> tuple[str, list[dict[str, Any]]]:
    """Search local references and format a concise, cited RAG context block for local AI."""
    cleaned_query = query.strip()
    if not cleaned_query:
        return "", []

    clamped_results = max(1, min(max_results, 12))
    try:
        search_res = search_references(
            settings,
            q=cleaned_query,
            collection=collection,
            limit=clamped_results,
            offset=0,
        )
    except ReferencesUnavailableError:
        return "", []

    items: list[dict[str, Any]] = list(search_res.get("items") or [])
    if not items:
        return "", []

    lines: list[str] = [
        "Relevant excerpts and assets from Gamefoundry's local reference library "
        "(cite collection/path and section when using these facts):"
    ]
    used_chars = len(lines[0])
    included: list[dict[str, Any]] = []

    for idx, item in enumerate(items, start=1):
        section = item.get("matchedSection") or ""
        snippet = str(item.get("snippet") or item.get("summary") or "").strip()
        header = (
            f"\n[{idx}] {item['title']} "
            f"(collection: {item['collection']}, path: {item['path']}, modality: {item['modality']}"
            + (f", section: {section}" if section else "")
            + ")"
        )
        block = f"{header}\n{snippet}" if snippet else header
        if used_chars + len(block) > max_chars and included:
            break
        lines.append(block)
        used_chars += len(block)
        included.append(item)

    return "\n".join(lines), included
