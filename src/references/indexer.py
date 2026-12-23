from __future__ import annotations

import csv
import io
import json
import logging
import mimetypes
import os
import re
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.config import Settings
from src.references.db import (
    SCHEMA_SQL,
    SCHEMA_VERSION,
    get_references_db_path,
    get_references_dir,
)

logger = logging.getLogger(__name__)

_DOCUMENT_EXTS: frozenset[str] = frozenset({".md", ".markdown", ".txt", ".rst", ".pdf"})
_TABLE_EXTS: frozenset[str] = frozenset({".csv", ".tsv"})
_IMAGE_EXTS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".svg", ".bmp"}
)
_SFX_EXTS: frozenset[str] = frozenset({".wav"})
_AUDIO_EXTS: frozenset[str] = frozenset({".mp3", ".ogg", ".flac", ".m4a", ".aiff"})
_SKIP_EXTS: frozenset[str] = frozenset({".zip", ".tar", ".gz", ".tgz", ".rar", ".7z", ".db"})

_EXTRA_MEDIA_TYPES: dict[str, str] = {
    ".md": "text/markdown; charset=utf-8",
    ".markdown": "text/markdown; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".tsv": "text/tab-separated-values; charset=utf-8",
    ".webp": "image/webp",
    ".heic": "image/heic",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".pdf": "application/pdf",
}

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_TOKEN_SPLIT_RE = re.compile(r"[^A-Za-z0-9]+")
_MAX_CHUNK_CHARS = 1600


@dataclass(frozen=True)
class IndexedChunk:
    section: str
    body: str


def guess_reference_media_type(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in _EXTRA_MEDIA_TYPES:
        return _EXTRA_MEDIA_TYPES[ext]
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


def classify_reference_modality(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in _DOCUMENT_EXTS:
        return "document"
    if ext in _TABLE_EXTS:
        return "table"
    if ext in _IMAGE_EXTS:
        return "image"
    if ext in _SFX_EXTS:
        return "sfx"
    if ext in _AUDIO_EXTS:
        return "audio"
    return "other"


def _normalize_key(raw: str) -> str:
    return " ".join(part.lower() for part in _TOKEN_SPLIT_RE.split(raw) if part)


def _humanize_name(path: Path, rel_parts: tuple[str, ...]) -> str:
    stem = path.stem
    # For generic card face names like Front.png / Back.png, include parent folder name.
    if stem.lower() in {"front", "back", "icon", "cover", "image"} and len(rel_parts) >= 2:
        parent = rel_parts[-2]
        cleaned_parent = re.sub(r"[_\-]+", " ", parent).strip()
        cleaned_stem = re.sub(r"[_\-]+", " ", stem).strip()
        return f"{cleaned_parent} ({cleaned_stem})"
    cleaned = re.sub(r"[_\-]+", " ", stem).strip()
    return cleaned or path.name


def _derive_tags(collection: str, rel_parts: tuple[str, ...], modality: str) -> list[str]:
    tags: list[str] = []
    seen: set[str] = set()

    def _add(raw: str) -> None:
        cleaned = " ".join(raw.strip().lower().split())
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            tags.append(cleaned)

    _add(collection)
    _add(modality)
    # Add folder segments and meaningful stem phrases
    for segment in rel_parts[1:-1]:
        _add(segment)
        normalized = _normalize_key(segment)
        if normalized:
            _add(normalized)
    stem = Path(rel_parts[-1]).stem if rel_parts else ""
    normalized_stem = _normalize_key(stem)
    if normalized_stem:
        _add(normalized_stem)
        for token in normalized_stem.split():
            if len(token) >= 3:
                _add(token)
    return tags


def _split_long_text(text: str, max_chars: int = _MAX_CHUNK_CHARS) -> list[str]:
    stripped = text.strip()
    if not stripped:
        return []
    if len(stripped) <= max_chars:
        return [stripped]

    paragraphs = re.split(r"\n\s*\n", stripped)
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    for para in paragraphs:
        p = para.strip()
        if not p:
            continue
        if len(p) > max_chars:
            if current:
                chunks.append("\n\n".join(current))
                current = []
                current_len = 0
            # Hard-wrap very long single paragraph on whitespace boundaries
            start = 0
            while start < len(p):
                end = min(len(p), start + max_chars)
                if end < len(p):
                    space = p.rfind(" ", start, end)
                    if space > start + max_chars // 2:
                        end = space
                piece = p[start:end].strip()
                if piece:
                    chunks.append(piece)
                start = end
            continue

        added = len(p) + (2 if current else 0)
        if current and current_len + added > max_chars:
            chunks.append("\n\n".join(current))
            current = [p]
            current_len = len(p)
        else:
            current.append(p)
            current_len += added

    if current:
        chunks.append("\n\n".join(current))
    return chunks


def _chunk_markdown(text: str) -> tuple[str | None, list[IndexedChunk]]:
    """Split markdown into heading-aware chunks and extract top-level H1 title if present."""
    first_h1: str | None = None
    heading_stack: list[tuple[int, str]] = []
    buffer: list[str] = []
    chunks: list[IndexedChunk] = []

    def _flush() -> None:
        raw_body = "\n".join(buffer).strip()
        if not raw_body:
            return
        section = " > ".join(title for _, title in heading_stack) or "Document"
        for idx, piece in enumerate(_split_long_text(raw_body)):
            label = section if idx == 0 else f"{section} (part {idx + 1})"
            chunks.append(IndexedChunk(section=label, body=piece))

    for line in text.splitlines():
        match = _HEADING_RE.match(line.strip())
        if match:
            _flush()
            buffer.clear()
            level = len(match.group(1))
            heading_text = match.group(2).strip()
            if level == 1 and first_h1 is None:
                first_h1 = heading_text
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, heading_text))
        else:
            buffer.append(line)

    _flush()
    if not chunks and text.strip():
        for piece in _split_long_text(text):
            chunks.append(IndexedChunk(section="Document", body=piece))
    return first_h1, chunks


def _chunk_csv(text: str, delimiter: str = ",") -> tuple[str, list[IndexedChunk], dict[str, str]]:
    """Parse CSV/TSV into readable row chunks and an entity-name -> row summary map."""
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    fieldnames = [f.strip() for f in (reader.fieldnames or []) if f and f.strip()]
    if not fieldnames:
        return text, [IndexedChunk(section="Table", body=p) for p in _split_long_text(text)], {}

    formatted_rows: list[str] = []
    entity_lookup: dict[str, str] = {}
    chunks: list[IndexedChunk] = []

    batch: list[str] = []
    batch_len = 0
    batch_start = 1

    for row_idx, row in enumerate(reader, start=1):
        pairs: list[str] = []
        first_val = ""
        for raw_key, raw_val in row.items():
            if raw_key is None:
                continue
            key = raw_key.strip()
            val = " ".join(str(raw_val or "").split())
            if key and val:
                if not first_val:
                    first_val = val
                pairs.append(f"{key}: {val}")
        if not pairs:
            continue
        line = " | ".join(pairs)
        formatted_rows.append(line)
        if first_val:
            norm = _normalize_key(first_val)
            if norm and norm not in entity_lookup:
                entity_lookup[norm] = line

        if batch and batch_len + len(line) + 1 > _MAX_CHUNK_CHARS:
            chunks.append(
                IndexedChunk(
                    section=f"Rows {batch_start}-{row_idx - 1}",
                    body="\n".join(batch),
                )
            )
            batch = [line]
            batch_len = len(line)
            batch_start = row_idx
        else:
            batch.append(line)
            batch_len += len(line) + 1

    if batch:
        chunks.append(
            IndexedChunk(
                section=f"Rows {batch_start}-{batch_start + len(batch) - 1}",
                body="\n".join(batch),
            )
        )

    full_text = "\n".join(formatted_rows)
    return full_text, chunks, entity_lookup


def _extract_pdf(path: Path) -> tuple[str, list[IndexedChunk], int]:
    """Extract text page-by-page from a PDF using pypdf, failing softly on unreadable files."""
    try:
        from pypdf import PdfReader
    except ImportError:
        logger.warning("pypdf not installed; indexing PDF metadata only for %s", path)
        return "", [], 0

    try:
        reader = PdfReader(str(path))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to read PDF %s: %s", path, exc)
        return "", [], 0

    page_count = len(reader.pages)
    all_pages: list[str] = []
    chunks: list[IndexedChunk] = []

    for page_idx, page in enumerate(reader.pages, start=1):
        try:
            raw_text = page.extract_text() or ""
        except Exception as exc:  # noqa: BLE001
            logger.debug("Failed extracting text from %s page %d: %s", path, page_idx, exc)
            raw_text = ""
        cleaned = re.sub(r"[ \t]+", " ", raw_text).strip()
        if not cleaned:
            continue
        all_pages.append(f"--- Page {page_idx} ---\n{cleaned}")
        for sub_idx, piece in enumerate(_split_long_text(cleaned)):
            section = (
                f"Page {page_idx}"
                if sub_idx == 0
                else f"Page {page_idx} (part {sub_idx + 1})"
            )
            chunks.append(IndexedChunk(section=section, body=piece))

    return "\n\n".join(all_pages), chunks, page_count


def _extract_markdown_file_notes(text: str) -> dict[str, str]:
    """Map referenced filenames in a markdown catalog to their section text."""
    notes: dict[str, str] = {}
    _, chunks = _chunk_markdown(text)
    file_ref_re = re.compile(
        r"`?([A-Za-z0-9_\-./]+\.(?:png|jpe?g|gif|webp|heic|wav|mp3|ogg|pdf))`?",
        flags=re.IGNORECASE,
    )
    for chunk in chunks:
        snippet = chunk.body.strip()
        if not snippet:
            continue
        for match in file_ref_re.finditer(f"{chunk.section}\n{snippet}"):
            filename = Path(match.group(1)).name.lower()
            if filename and filename not in notes:
                notes[filename] = f"{chunk.section}: {snippet[:600]}"
    return notes


def _build_summary(text: str, fallback: str, max_len: int = 240) -> str:
    cleaned = " ".join(text.split())
    if not cleaned:
        return fallback[:max_len]
    if len(cleaned) <= max_len:
        return cleaned
    cut = cleaned[:max_len].rsplit(" ", 1)[0]
    return f"{cut}..."


def _discover_reference_files(references_dir: Path) -> list[Path]:
    if not references_dir.is_dir():
        return []
    discovered: list[Path] = []
    for root, dirs, files in os.walk(references_dir):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for fname in sorted(files):
            if fname.startswith(".") or fname == "Thumbs.db":
                continue
            path = Path(root) / fname
            if path.suffix.lower() in _SKIP_EXTS:
                continue
            if path.is_file():
                discovered.append(path)
    return discovered


def rebuild_references_index(settings: Settings) -> dict[str, Any]:
    """Scan settings.references_dir and atomically rebuild settings.references_db_path."""
    ref_dir = get_references_dir(settings)
    db_path = get_references_db_path(settings)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    files = _discover_reference_files(ref_dir)

    # First pass: parse text/table documents and gather companion metadata per collection.
    collection_entities: dict[str, dict[str, str]] = {}
    collection_file_notes: dict[str, dict[str, str]] = {}
    parsed_entries: list[dict[str, Any]] = []

    for path in files:
        rel_path = path.relative_to(ref_dir)
        rel_parts = rel_path.parts
        collection = rel_parts[0] if len(rel_parts) >= 2 else "general"
        rel_posix = rel_path.as_posix()
        ext = path.suffix.lower()
        modality = classify_reference_modality(path)
        media_type = guess_reference_media_type(path)
        stat = path.stat()
        title = _humanize_name(path, rel_parts)
        tags = _derive_tags(collection, rel_parts, modality)
        content_text = ""
        chunks: list[IndexedChunk] = []
        page_count = 0

        if ext in {".md", ".markdown"}:
            raw_text = path.read_text(encoding="utf-8", errors="replace")
            h1, chunks = _chunk_markdown(raw_text)
            if h1:
                title = h1
            content_text = raw_text
            notes = _extract_markdown_file_notes(raw_text)
            if notes:
                collection_file_notes.setdefault(collection, {}).update(notes)
        elif ext in {".txt", ".rst"}:
            raw_text = path.read_text(encoding="utf-8", errors="replace")
            content_text = raw_text
            chunks = [
                IndexedChunk(section=f"Part {idx}" if idx > 1 else "Document", body=piece)
                for idx, piece in enumerate(_split_long_text(raw_text), start=1)
            ]
        elif ext in _TABLE_EXTS:
            raw_text = path.read_text(encoding="utf-8-sig", errors="replace")
            delimiter = "\t" if ext == ".tsv" else ","
            content_text, chunks, entity_map = _chunk_csv(raw_text, delimiter=delimiter)
            if entity_map:
                collection_entities.setdefault(collection, {}).update(entity_map)
        elif ext == ".pdf":
            content_text, chunks, page_count = _extract_pdf(path)

        parsed_entries.append(
            {
                "collection": collection,
                "rel_path": rel_posix,
                "rel_parts": rel_parts,
                "filename_lower": path.name.lower(),
                "title": title,
                "modality": modality,
                "media_type": media_type,
                "ext": ext,
                "size_bytes": stat.st_size,
                "mtime": stat.st_mtime,
                "tags": tags,
                "content_text": content_text,
                "chunks": chunks,
                "page_count": page_count,
            }
        )

    # Second pass: enrich media/untexted entries with companion CSV & catalog descriptions.
    for entry in parsed_entries:
        if entry["chunks"]:
            continue
        collection = entry["collection"]
        rel_parts: tuple[str, ...] = entry["rel_parts"]
        companion_bits: list[str] = []

        file_note = collection_file_notes.get(collection, {}).get(entry["filename_lower"])
        if file_note:
            companion_bits.append(file_note)

        # Match parent folder or filename stem against collection CSV entities (e.g. Frost_Troll)
        entities = collection_entities.get(collection, {})
        candidate_keys = [
            _normalize_key(entry["title"]),
            _normalize_key(Path(entry["rel_path"]).stem),
        ]
        if len(rel_parts) >= 2:
            candidate_keys.append(_normalize_key(rel_parts[-2]))
        for key in candidate_keys:
            if key and key in entities:
                companion_bits.append(entities[key])
                break

        meta_body_parts = [
            f"Title: {entry['title']}",
            f"Collection: {collection}",
            f"Modality: {entry['modality']}",
            f"Path: {entry['rel_path']}",
        ]
        if companion_bits:
            meta_body_parts.extend(companion_bits)

        meta_body = "\n".join(meta_body_parts)
        entry["content_text"] = meta_body
        entry["chunks"] = [IndexedChunk(section="Metadata", body=meta_body)]

    # Write atomically into a temp SQLite file and swap into place.
    fd, tmp_name = tempfile.mkstemp(
        prefix=".references-",
        suffix=".db.tmp",
        dir=str(db_path.parent),
    )
    os.close(fd)
    tmp_path = Path(tmp_name)

    total_items = 0
    total_chunks = 0
    collections_seen: set[str] = set()

    try:
        conn = sqlite3.connect(str(tmp_path))
        try:
            conn.executescript(SCHEMA_SQL)
            for entry in parsed_entries:
                tags: list[str] = entry["tags"]
                tags_text = " ".join(tags)
                summary = _build_summary(
                    entry["content_text"],
                    fallback=f"{entry['title']} ({entry['modality']} in {entry['collection']})",
                )
                cur = conn.execute(
                    """
                    INSERT INTO reference_items (
                        collection, rel_path, title, modality, media_type, ext,
                        size_bytes, mtime, tags_json, tags_text, summary,
                        content_text, page_count
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry["collection"],
                        entry["rel_path"],
                        entry["title"],
                        entry["modality"],
                        entry["media_type"],
                        entry["ext"],
                        entry["size_bytes"],
                        entry["mtime"],
                        json.dumps(tags, ensure_ascii=False),
                        tags_text,
                        summary,
                        entry["content_text"],
                        entry["page_count"],
                    ),
                )
                item_id = int(cur.lastrowid)
                total_items += 1
                collections_seen.add(entry["collection"])

                for idx, chunk in enumerate(entry["chunks"]):
                    conn.execute(
                        """
                        INSERT INTO reference_chunks (
                            item_id, chunk_index, section, title, tags_text, body
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            item_id,
                            idx,
                            chunk.section,
                            entry["title"],
                            tags_text,
                            chunk.body,
                        ),
                    )
                    total_chunks += 1

            conn.execute("INSERT INTO reference_chunks_fts(reference_chunks_fts) VALUES('rebuild')")

            built_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
            meta_rows = [
                ("schema_version", SCHEMA_VERSION),
                ("built_at", built_at),
                ("source_dir", str(ref_dir)),
                ("items_count", str(total_items)),
                ("chunks_count", str(total_chunks)),
            ]
            conn.executemany("INSERT INTO index_meta (key, value) VALUES (?, ?)", meta_rows)
            conn.commit()
        finally:
            conn.close()

        os.replace(tmp_path, db_path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise

    return {
        "ok": True,
        "referencesDir": str(ref_dir),
        "dbPath": str(db_path),
        "collections": sorted(collections_seen),
        "collectionsCount": len(collections_seen),
        "itemsCount": total_items,
        "chunksCount": total_chunks,
    }


def references_index_is_stale(settings: Settings) -> bool:
    """Return True when references.db is missing items or older than source files."""
    db_path = get_references_db_path(settings)
    ref_dir = get_references_dir(settings)
    if not db_path.is_file():
        return bool(ref_dir.is_dir() and _discover_reference_files(ref_dir))
    files = _discover_reference_files(ref_dir)
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            items_row = conn.execute("SELECT COUNT(*) FROM reference_items").fetchone()
            items_count = int(items_row[0]) if items_row else 0
        finally:
            conn.close()
    except sqlite3.Error:
        return True
    if items_count != len(files):
        return True
    if not files:
        return False
    newest_source = max(path.stat().st_mtime for path in files)
    return newest_source > db_path.stat().st_mtime


def ensure_references_index(settings: Settings) -> bool:
    """Build or refresh references.db when it is missing or stale."""
    db_path = get_references_db_path(settings)
    ref_dir = get_references_dir(settings)
    if db_path.is_file() and not references_index_is_stale(settings):
        return True
    if not ref_dir.is_dir():
        return db_path.is_file()
    if not _discover_reference_files(ref_dir):
        return db_path.is_file()
    rebuild_references_index(settings)
    return db_path.is_file()
