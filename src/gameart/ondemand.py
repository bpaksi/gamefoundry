from __future__ import annotations

import json
import logging
from typing import Any
from urllib.parse import urlparse

import httpx

from src.config import Settings
from src.gameart.cache import resolve_cached_file, validate_file_name
from src.gameart.db import AssetNotFoundError, open_readonly_db

logger = logging.getLogger(__name__)

MAX_ONDEMAND_FILE_BYTES = 64 * 1024 * 1024
DOWNLOAD_TIMEOUT = 30.0
ALLOWED_SCHEMES = frozenset({"http", "https"})


def _parse_files(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return parsed if isinstance(parsed, list) else []


def _safe_download_url(raw_url: str) -> str | None:
    url = raw_url.strip()
    if not url:
        return None
    parsed = urlparse(url)
    if parsed.scheme not in ALLOWED_SCHEMES or not parsed.netloc:
        return None
    return url


def cache_asset_files(
    settings: Settings,
    asset_id: int,
    *,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Download catalog-listed files for one asset into hf_cache/assets/{id}/."""
    with open_readonly_db(settings.db_path) as conn:
        row = conn.execute(
            "SELECT files_json FROM assets WHERE id = ?",
            (asset_id,),
        ).fetchone()
        if row is None:
            raise AssetNotFoundError(f"Asset {asset_id} not found")

    raw_files = _parse_files(row["files_json"])
    results: list[dict[str, Any]] = []
    cached_count = 0
    skipped_count = 0
    failed_count = 0

    dest_dir = settings.hf_cache_dir / "assets" / str(asset_id)
    dest_dir.mkdir(parents=True, exist_ok=True)

    client_kwargs: dict[str, Any] = {
        "timeout": DOWNLOAD_TIMEOUT,
        "follow_redirects": True,
    }
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        for entry in raw_files:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name") or "").strip()
            if not name:
                continue
            try:
                safe_name = validate_file_name(name)
            except Exception as exc:  # noqa: BLE001
                failed_count += 1
                results.append({"name": name, "status": "failed", "reason": str(exc)})
                continue

            existing = resolve_cached_file(
                settings.hf_cache_dir,
                asset_id,
                safe_name,
                allowed_names={safe_name},
            )
            if existing is not None:
                cached_count += 1
                results.append(
                    {
                        "name": safe_name,
                        "status": "cached",
                        "localPath": str(existing),
                    }
                )
                continue

            url = _safe_download_url(str(entry.get("url") or ""))
            if url is None:
                skipped_count += 1
                results.append(
                    {
                        "name": safe_name,
                        "status": "skipped",
                        "reason": "Catalog file has no downloadable http(s) URL",
                    }
                )
                continue

            dest = (dest_dir / safe_name).resolve()
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.is_relative_to(dest_dir.resolve()):
                failed_count += 1
                results.append(
                    {
                        "name": safe_name,
                        "status": "failed",
                        "reason": "Resolved cache path escaped asset directory",
                    }
                )
                continue

            tmp_path = dest.with_suffix(dest.suffix + ".tmp")
            try:
                with client.stream("GET", url) as response:
                    response.raise_for_status()
                    written = 0
                    with tmp_path.open("wb") as handle:
                        for chunk in response.iter_bytes():
                            written += len(chunk)
                            if written > MAX_ONDEMAND_FILE_BYTES:
                                raise ValueError(
                                    f"File exceeds {MAX_ONDEMAND_FILE_BYTES} byte on-demand limit"
                                )
                            handle.write(chunk)
                tmp_path.replace(dest)
                cached_count += 1
                results.append(
                    {
                        "name": safe_name,
                        "status": "downloaded",
                        "bytes": written,
                        "localPath": str(dest),
                    }
                )
            except Exception as exc:  # noqa: BLE001
                tmp_path.unlink(missing_ok=True)
                failed_count += 1
                logger.warning(
                    "On-demand cache failed for asset %s %s: %s",
                    asset_id,
                    safe_name,
                    exc,
                )
                results.append({"name": safe_name, "status": "failed", "reason": str(exc)})

    return {
        "assetId": asset_id,
        "cachedFilesCount": cached_count,
        "skippedCount": skipped_count,
        "failedCount": failed_count,
        "files": results,
    }


def cache_assets(
    settings: Settings,
    asset_ids: list[int],
    *,
    transport: httpx.BaseTransport | None = None,
) -> list[dict[str, Any]]:
    """Cache files for a bounded set of pinned or exported assets."""
    reports: list[dict[str, Any]] = []
    seen: set[int] = set()
    for asset_id in asset_ids:
        if asset_id in seen:
            continue
        seen.add(asset_id)
        try:
            reports.append(cache_asset_files(settings, asset_id, transport=transport))
        except AssetNotFoundError as exc:
            reports.append(
                {
                    "assetId": asset_id,
                    "cachedFilesCount": 0,
                    "skippedCount": 0,
                    "failedCount": 1,
                    "files": [],
                    "reason": str(exc),
                }
            )
    return reports
