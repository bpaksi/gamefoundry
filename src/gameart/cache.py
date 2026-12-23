from __future__ import annotations

import mimetypes
import os
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from src.gameart.db import InvalidFilePathError

_CATALOG_MEDIA_SUFFIXES: frozenset[str] = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".bmp",
        ".tga",
        ".svg",
        ".wav",
        ".ogg",
        ".oga",
        ".mp3",
        ".flac",
        ".m4a",
        ".aac",
        ".opus",
    }
)

MEDIA_TYPE_FALLBACKS: dict[str, str] = {
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".opus": "audio/opus",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".tga": "image/x-tga",
    ".zip": "application/zip",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".pdf": "application/pdf",
    ".glb": "model/gltf-binary",
    ".gltf": "model/gltf+json",
    ".obj": "text/plain",
}


def guess_media_type(filename: str) -> str:
    """Return a reliable MIME type for common image, audio, and archive formats."""
    suffix = Path(filename).suffix.lower()
    if suffix in MEDIA_TYPE_FALLBACKS:
        return MEDIA_TYPE_FALLBACKS[suffix]
    guessed, _ = mimetypes.guess_type(filename)
    return guessed or "application/octet-stream"


def validate_file_name(name: str) -> str:
    """Validate an asset-relative filename and reject path traversal attempts."""
    if not name or not name.strip():
        raise InvalidFilePathError("Filename must not be empty")

    for candidate in (name, unquote(name)):
        if "\x00" in candidate:
            raise InvalidFilePathError("Filename contains NUL byte")
        if "\\" in candidate:
            raise InvalidFilePathError("Backslashes are not allowed in filename")
        if candidate.startswith("/") or candidate.startswith("~"):
            raise InvalidFilePathError("Absolute paths are not allowed")
        parts = candidate.split("/")
        if any(part in ("", ".", "..") for part in parts):
            raise InvalidFilePathError("Path traversal segments are not allowed")
        if len(parts[0]) >= 2 and parts[0][1] == ":":
            raise InvalidFilePathError("Drive-qualified paths are not allowed")

    return name


def _check_candidate(cache_root: Path, candidate: Path) -> Path | None:
    """Resolve candidate and ensure it never escapes cache_root."""
    if not candidate.exists() and not candidate.is_symlink():
        return None

    resolved = candidate.resolve(strict=False)
    if not resolved.is_relative_to(cache_root):
        raise InvalidFilePathError("Resolved path escapes hf_cache directory")

    if resolved == cache_root or not resolved.is_file():
        return None

    return resolved


def resolve_cached_file(
    hf_cache_dir: Path,
    asset_id: int,
    name: str,
    *,
    allowed_names: set[str] | None = None,
) -> Path | None:
    """Locate a cached file for an asset inside hf_cache_dir in deterministic order."""
    safe_name = validate_file_name(name)
    cache_root = hf_cache_dir.resolve()

    candidates: list[Path] = [
        cache_root / "assets" / str(asset_id) / safe_name,
        cache_root / str(asset_id) / safe_name,
    ]
    if allowed_names is not None and safe_name in allowed_names:
        candidates.append(cache_root / safe_name)

    for candidate in candidates:
        found = _check_candidate(cache_root, candidate)
        if found is not None:
            return found

    return None


def check_media_cache(hf_cache_dir: Path) -> dict[str, Any]:
    """Report local catalog media coverage without scanning every oga.db asset."""
    cache_root = hf_cache_dir
    cached_media = 0
    cache_bytes = 0
    file_count = 0
    if cache_root.is_dir():
        for root, _dirs, files in os.walk(cache_root):
            for name in files:
                path = Path(root) / name
                try:
                    size = path.stat().st_size
                except OSError:
                    continue
                file_count += 1
                cache_bytes += size
                if path.suffix.lower() in _CATALOG_MEDIA_SUFFIXES:
                    cached_media += 1

    ready = cached_media > 0
    payload: dict[str, Any] = {
        "ready": ready,
        "cacheDir": str(cache_root),
        "fileCount": file_count,
        "cachedMediaFiles": cached_media,
        "cacheBytes": cache_bytes,
        "layout": "hf_cache/assets/{assetId}/{fileName}",
        "remotePreviewFallback": True,
    }
    if not ready:
        payload["reason"] = (
            "No local catalog media files are cached; search metadata, attribution, "
            "and remote previewUrls remain available"
        )
    return payload
