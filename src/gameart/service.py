from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import quote

from src.config import Settings
from src.gameart.attribution import build_attribution
from src.gameart.cache import guess_media_type, resolve_cached_file, validate_file_name
from src.gameart.db import (
    AssetNotFoundError,
    CachedFileNotFoundError,
    InvalidFilePathError,
    open_readonly_db,
)

ART_TYPE_TO_MODALITY: dict[str, str] = {
    "2d art": "image",
    "concept art": "image",
    "texture": "image",
    "sound effect": "sfx",
    "music": "audio",
    "3d art": "3d",
    "document": "document",
}

TYPE_FILTER_ALIASES: dict[str, tuple[str, ...]] = {
    "image": ("2d art", "concept art", "texture"),
    "images": ("2d art", "concept art", "texture"),
    "sfx": ("sound effect",),
    "audio": ("music", "sound effect"),
    "music": ("music",),
    "3d": ("3d art",),
    "document": ("document",),
    "documents": ("document",),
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
    }
)

_TOKEN_RE = re.compile(r"[^\W_]+", flags=re.UNICODE)


def classify_modality(art_type: str) -> str:
    """Map an OpenGameArt art_type string to a normalized modality bucket."""
    return ART_TYPE_TO_MODALITY.get(art_type.strip().lower(), "other")


def _split_csv(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def expand_type_filters(raw_type: str | None) -> list[str]:
    """Expand comma-separated art types and modality aliases to lowercased art_type names."""
    expanded: list[str] = []
    seen: set[str] = set()
    for token in _split_csv(raw_type):
        key = token.lower()
        targets = TYPE_FILTER_ALIASES.get(key, (key,))
        for target in targets:
            if target not in seen:
                seen.add(target)
                expanded.append(target)
    return expanded


def build_fts_query(raw_query: str | None) -> str | None:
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

    return " OR ".join(f'"{tok}"*' for tok in deduped)


def _parse_json_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return parsed if isinstance(parsed, list) else []


def _parse_string_list(raw: str | None) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for item in _parse_json_list(raw):
        if isinstance(item, str):
            text = item.strip()
            if text and text not in seen:
                seen.add(text)
                result.append(text)
    return result


def _serialize_asset(row: sqlite3.Row, hf_cache_dir: Path) -> dict[str, Any]:
    asset_id = int(row["id"])
    title = str(row["title"] or "")
    art_type = str(row["art_type"] or "Unknown")
    author = str(row["author"] or "")
    description = str(row["description"] or "")
    url = str(row["url"] or "")
    source_repo = str(row["source_repo"] or "")

    tags = _parse_string_list(row["tags_json"])
    if not tags and row["tags_text"]:
        tags = [t.strip() for t in str(row["tags_text"]).split(",") if t.strip()]

    licenses = _parse_string_list(row["licenses_json"])
    preview_urls = _parse_string_list(row["preview_images_json"])

    raw_files = _parse_json_list(row["files_json"])
    allowed_names: set[str] = set()
    parsed_files: list[dict[str, Any]] = []
    for entry in raw_files:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        allowed_names.add(name)
        parsed_files.append(entry)

    files: list[dict[str, Any]] = []
    cached_count = 0
    for entry in parsed_files:
        name = str(entry.get("name") or "").strip()
        file_url = str(entry.get("url") or "").strip()
        size = str(entry.get("size") or "").strip()
        try:
            cached_path = resolve_cached_file(
                hf_cache_dir,
                asset_id,
                name,
                allowed_names=allowed_names,
            )
            is_cached = cached_path is not None
        except InvalidFilePathError:
            is_cached = False

        if is_cached:
            cached_count += 1

        files.append(
            {
                "name": name,
                "url": file_url,
                "size": size,
                "mediaType": guess_media_type(name),
                "cached": is_cached,
                "streamUrl": f"/api/art/assets/{asset_id}/files/{quote(name, safe='/')}",
            }
        )

    total_files = len(files)
    return {
        "id": asset_id,
        "title": title,
        "artType": art_type,
        "modality": classify_modality(art_type),
        "author": author,
        "description": description,
        "url": url,
        "sourceRepo": source_repo,
        "tags": tags,
        "licenses": licenses,
        "attribution": build_attribution(title, author, licenses, url),
        "previewUrls": preview_urls,
        "files": files,
        "cacheStatus": {
            "cachedFilesCount": cached_count,
            "totalFilesCount": total_files,
            "fullyCached": total_files > 0 and cached_count == total_files,
        },
    }


def search_assets(
    settings: Settings,
    *,
    q: str | None = None,
    art_type: str | None = None,
    license_filter: str | None = None,
    tags: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    """Multi-modal search over oga.db with FTS5, filters, pagination, and modality summary."""
    clamped_limit = max(1, min(limit, 100))
    clamped_offset = max(0, offset)

    fts_query = build_fts_query(q)
    type_filters = expand_type_filters(art_type)
    license_filters = [lic.lower() for lic in _split_csv(license_filter)]
    tag_filters = [tag.lower() for tag in _split_csv(tags)]

    from_clause = "FROM assets a"
    where_clauses: list[str] = []
    params: list[Any] = []

    if fts_query is not None:
        from_clause += " JOIN assets_fts ON assets_fts.rowid = a.id"
        where_clauses.append("assets_fts MATCH ?")
        params.append(fts_query)

    if type_filters:
        placeholders = ", ".join("?" for _ in type_filters)
        where_clauses.append(f"LOWER(a.art_type) IN ({placeholders})")
        params.extend(type_filters)

    if license_filters:
        placeholders = ", ".join("?" for _ in license_filters)
        where_clauses.append(
            "EXISTS ("
            "SELECT 1 FROM asset_licenses al "
            f"WHERE al.asset_id = a.id AND LOWER(al.license) IN ({placeholders})"
            ")"
        )
        params.extend(license_filters)

    for tag in tag_filters:
        where_clauses.append(
            "("
            "EXISTS (SELECT 1 FROM json_each(a.tags_json) WHERE LOWER(TRIM(value)) = ?) "
            "OR (' ' || LOWER(REPLACE(a.tags_text, ',', ' ')) || ' ') LIKE ?"
            ")"
        )
        params.append(tag)
        params.append(f"% {tag} %")

    where_sql = f" WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
    order_sql = (
        " ORDER BY bm25(assets_fts), a.id ASC"
        if fts_query is not None
        else " ORDER BY a.id ASC"
    )

    with open_readonly_db(settings.db_path) as conn:
        modality_rows = conn.execute(
            f"SELECT a.art_type, COUNT(*) AS cnt {from_clause}{where_sql} GROUP BY a.art_type",
            params,
        ).fetchall()

        total = 0
        by_modality: dict[str, int] = {}
        for mrow in modality_rows:
            cnt = int(mrow["cnt"])
            total += cnt
            modality = classify_modality(str(mrow["art_type"] or ""))
            by_modality[modality] = by_modality.get(modality, 0) + cnt

        item_rows = conn.execute(
            f"SELECT a.* {from_clause}{where_sql}{order_sql} LIMIT ? OFFSET ?",
            [*params, clamped_limit, clamped_offset],
        ).fetchall()

    items = [_serialize_asset(row, settings.hf_cache_dir) for row in item_rows]
    return {
        "query": q or "",
        "total": total,
        "limit": clamped_limit,
        "offset": clamped_offset,
        "hasMore": (clamped_offset + len(items)) < total,
        "byModality": by_modality,
        "items": items,
    }


def get_asset(settings: Settings, asset_id: int) -> dict[str, Any]:
    """Fetch full metadata, cache status, and attribution for a single asset."""
    with open_readonly_db(settings.db_path) as conn:
        row = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
        if row is None:
            raise AssetNotFoundError(f"Asset {asset_id} not found")

    return _serialize_asset(row, settings.hf_cache_dir)


def get_asset_file(settings: Settings, asset_id: int, name: str) -> tuple[Path, str]:
    """Validate filename, verify asset membership, and resolve the cached file path + MIME type."""
    safe_name = validate_file_name(name)

    with open_readonly_db(settings.db_path) as conn:
        row = conn.execute(
            "SELECT files_json FROM assets WHERE id = ?",
            (asset_id,),
        ).fetchone()
        if row is None:
            raise AssetNotFoundError(f"Asset {asset_id} not found")

    raw_files = _parse_json_list(row["files_json"])
    allowed_names = {
        str(entry.get("name") or "").strip()
        for entry in raw_files
        if isinstance(entry, dict) and str(entry.get("name") or "").strip()
    }

    if safe_name not in allowed_names:
        raise CachedFileNotFoundError(
            f"File '{safe_name}' is not listed on asset {asset_id}"
        )

    resolved = resolve_cached_file(
        settings.hf_cache_dir,
        asset_id,
        safe_name,
        allowed_names=allowed_names,
    )
    if resolved is None:
        raise CachedFileNotFoundError(
            f"File '{safe_name}' for asset {asset_id} is not cached locally"
        )

    return resolved, guess_media_type(safe_name)


def get_facets(settings: Settings, *, top_tags_limit: int = 50) -> dict[str, Any]:
    """Return available asset types, licenses, and top tags with counts."""
    clamped_tags = max(1, min(top_tags_limit, 200))

    with open_readonly_db(settings.db_path) as conn:
        total_row = conn.execute("SELECT COUNT(*) AS cnt FROM assets").fetchone()
        total_assets = int(total_row["cnt"]) if total_row else 0

        type_rows = conn.execute(
            """
            SELECT art_type, COUNT(*) AS cnt
            FROM assets
            GROUP BY art_type
            ORDER BY cnt DESC, art_type ASC
            """
        ).fetchall()

        license_rows = conn.execute(
            """
            SELECT license, COUNT(DISTINCT asset_id) AS cnt
            FROM asset_licenses
            WHERE TRIM(license) != ''
            GROUP BY license
            ORDER BY cnt DESC, license ASC
            """
        ).fetchall()

        tag_rows = conn.execute("SELECT tags_json FROM assets").fetchall()

    tag_counts: Counter[str] = Counter()
    for row in tag_rows:
        for tag in _parse_string_list(row["tags_json"]):
            normalized = tag.strip().lower()
            if normalized:
                tag_counts[normalized] += 1

    top_tags = [
        {"tag": tag, "count": count}
        for tag, count in sorted(tag_counts.items(), key=lambda pair: (-pair[1], pair[0]))[
            :clamped_tags
        ]
    ]

    types = [
        {
            "type": str(row["art_type"] or "Unknown"),
            "modality": classify_modality(str(row["art_type"] or "Unknown")),
            "count": int(row["cnt"]),
        }
        for row in type_rows
    ]

    licenses = [
        {"license": str(row["license"]), "count": int(row["cnt"])}
        for row in license_rows
    ]

    return {
        "totalAssets": total_assets,
        "types": types,
        "licenses": licenses,
        "topTags": top_tags,
    }
