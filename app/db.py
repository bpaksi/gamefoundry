from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import DB_PATH

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS assets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    art_type TEXT NOT NULL DEFAULT 'Unknown',
    author TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    tags_json TEXT NOT NULL DEFAULT '[]',
    tags_text TEXT NOT NULL DEFAULT '',
    licenses_json TEXT NOT NULL DEFAULT '[]',
    files_json TEXT NOT NULL DEFAULT '[]',
    preview_images_json TEXT NOT NULL DEFAULT '[]',
    source_repo TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS asset_licenses (
    asset_id INTEGER NOT NULL,
    license TEXT NOT NULL,
    FOREIGN KEY (asset_id) REFERENCES assets(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_assets_art_type ON assets(art_type);
CREATE INDEX IF NOT EXISTS idx_assets_source_repo ON assets(source_repo);
CREATE INDEX IF NOT EXISTS idx_asset_licenses_license ON asset_licenses(license);
CREATE INDEX IF NOT EXISTS idx_asset_licenses_asset_id ON asset_licenses(asset_id);

CREATE VIRTUAL TABLE IF NOT EXISTS assets_fts USING fts5(
    title,
    tags_text,
    description,
    author,
    content='assets',
    content_rowid='id'
);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db(db_path: Path = DB_PATH) -> None:
    with get_connection(db_path) as conn:
        conn.executescript(SCHEMA_SQL)


def _sanitize_fts_query(query: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9_]+", query.strip())
    if not tokens:
        return ""
    return " ".join(f'"{t}"*' for t in tokens)


def replace_catalog(
    records: list[dict[str, Any]],
    repos: list[str],
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Atomically replace the OGA catalog and rebuild the FTS5 index."""
    init_db(db_path)
    now = datetime.now(timezone.utc).isoformat()

    with get_connection(db_path) as conn:
        conn.execute("DELETE FROM asset_licenses")
        conn.execute("DELETE FROM assets")

        seen_urls: set[str] = set()
        inserted = 0

        for rec in records:
            url = (rec.get("url") or "").strip()
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)

            tags = rec.get("tags") or []
            licenses = rec.get("licenses") or []
            files = rec.get("files") or []
            previews = rec.get("preview_images") or []

            cur = conn.execute(
                """
                INSERT INTO assets (
                    url, title, art_type, author, description,
                    tags_json, tags_text, licenses_json, files_json,
                    preview_images_json, source_repo
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    url,
                    rec.get("title") or "Untitled",
                    rec.get("art_type") or "Unknown",
                    rec.get("author") or "",
                    rec.get("description") or "",
                    json.dumps(tags, ensure_ascii=False),
                    " ".join(str(t) for t in tags),
                    json.dumps(licenses, ensure_ascii=False),
                    json.dumps(files, ensure_ascii=False),
                    json.dumps(previews, ensure_ascii=False),
                    rec.get("source_repo") or "",
                ),
            )
            asset_id = cur.lastrowid
            if licenses:
                conn.executemany(
                    "INSERT INTO asset_licenses (asset_id, license) VALUES (?, ?)",
                    [(asset_id, str(lic)) for lic in dict.fromkeys(licenses)],
                )
            inserted += 1

        conn.execute("INSERT INTO assets_fts(assets_fts) VALUES('rebuild')")
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            ("last_indexed_at", now),
        )
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            ("repos_json", json.dumps(repos)),
        )
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            ("total_rows", str(inserted)),
        )

    return get_stats(db_path)


def _row_to_asset(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "url": row["url"],
        "title": row["title"],
        "art_type": row["art_type"],
        "author": row["author"],
        "description": row["description"],
        "tags": json.loads(row["tags_json"] or "[]"),
        "licenses": json.loads(row["licenses_json"] or "[]"),
        "files": json.loads(row["files_json"] or "[]"),
        "preview_images": json.loads(row["preview_images_json"] or "[]"),
        "source_repo": row["source_repo"],
    }


def get_stats(db_path: Path = DB_PATH) -> dict[str, Any]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        total = conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
        meta_rows = dict(conn.execute("SELECT key, value FROM meta").fetchall())

        art_types = [
            {"name": r[0], "count": r[1]}
            for r in conn.execute(
                "SELECT art_type, COUNT(*) AS c FROM assets GROUP BY art_type ORDER BY c DESC, art_type ASC"
            ).fetchall()
        ]
        licenses = [
            {"name": r[0], "count": r[1]}
            for r in conn.execute(
                "SELECT license, COUNT(*) AS c FROM asset_licenses GROUP BY license ORDER BY c DESC, license ASC"
            ).fetchall()
        ]
        source_repos = [
            {"name": r[0], "count": r[1]}
            for r in conn.execute(
                "SELECT source_repo, COUNT(*) AS c FROM assets GROUP BY source_repo ORDER BY c DESC, source_repo ASC"
            ).fetchall()
        ]

    return {
        "total_assets": total,
        "last_indexed_at": meta_rows.get("last_indexed_at"),
        "repos": json.loads(meta_rows.get("repos_json", "[]")),
        "art_types": art_types,
        "licenses": licenses,
        "source_repos": source_repos,
    }


def search_assets(
    q: str = "",
    art_type: str = "",
    license_name: str = "",
    source_repo: str = "",
    page: int = 1,
    limit: int = 24,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    init_db(db_path)
    page = max(1, page)
    limit = max(1, min(100, limit))
    offset = (page - 1) * limit

    fts_query = _sanitize_fts_query(q)
    joins: list[str] = []
    wheres: list[str] = []
    params: list[Any] = []

    if fts_query:
        joins.append("JOIN assets_fts ON assets_fts.rowid = assets.id")
        wheres.append("assets_fts MATCH ?")
        params.append(fts_query)

    if art_type:
        wheres.append("assets.art_type = ?")
        params.append(art_type)

    if license_name:
        joins.append("JOIN asset_licenses al ON al.asset_id = assets.id")
        wheres.append("al.license = ?")
        params.append(license_name)

    if source_repo:
        wheres.append("assets.source_repo = ?")
        params.append(source_repo)

    join_sql = " ".join(joins)
    where_sql = f"WHERE {' AND '.join(wheres)}" if wheres else ""
    order_sql = "ORDER BY bm25(assets_fts), assets.id DESC" if fts_query else "ORDER BY assets.id DESC"

    count_sql = f"SELECT COUNT(DISTINCT assets.id) FROM assets {join_sql} {where_sql}"
    query_sql = (
        f"SELECT DISTINCT assets.* FROM assets {join_sql} {where_sql} "
        f"{order_sql} LIMIT ? OFFSET ?"
    )

    with get_connection(db_path) as conn:
        total = conn.execute(count_sql, params).fetchone()[0]
        rows = conn.execute(query_sql, [*params, limit, offset]).fetchall()

    return {
        "total": total,
        "page": page,
        "limit": limit,
        "pages": (total + limit - 1) // limit if total else 0,
        "items": [_row_to_asset(r) for r in rows],
    }


def get_asset(asset_id: int, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
    return _row_to_asset(row) if row else None
