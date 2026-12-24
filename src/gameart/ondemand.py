from __future__ import annotations

import json
import logging
import tempfile
import zipfile
from pathlib import Path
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
CATALOG_HOST = "opengameart.org"


class DownloadError(Exception):
    """A catalog file that could not be downloaded, and why."""


class FileTooLargeError(DownloadError):
    """A catalog file over the on-demand limit."""


def _is_catalog_host(host: str | None) -> bool:
    return host is not None and (host == CATALOG_HOST or host.endswith(f".{CATALOG_HOST}"))


def _refuse_other_hosts(request: httpx.Request) -> None:
    """Runs for every request, so a redirect cannot lead anywhere else either."""
    if request.url.scheme not in ALLOWED_SCHEMES or not _is_catalog_host(request.url.host):
        raise DownloadError(f"{request.url.host} is not the catalog's own site")


def _client(transport: httpx.BaseTransport | None) -> httpx.Client:
    options: dict[str, Any] = {
        "timeout": DOWNLOAD_TIMEOUT,
        "follow_redirects": True,
        "event_hooks": {"request": [_refuse_other_hosts]},
    }
    if transport is not None:
        options["transport"] = transport
    return httpx.Client(**options)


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


def _download(client: httpx.Client, raw_url: str, dest_dir: Path, name: str) -> tuple[Path, int]:
    """Download one file into dest_dir. It appears there whole or not at all."""
    url = _safe_download_url(raw_url)
    if url is None:
        raise DownloadError("Catalog file has no downloadable http(s) URL")
    dest = (dest_dir / name).resolve()
    if not dest.is_relative_to(dest_dir.resolve()):
        raise DownloadError("Resolved cache path escaped asset directory")
    dest.parent.mkdir(parents=True, exist_ok=True)
    too_large = f"File exceeds {MAX_ONDEMAND_FILE_BYTES} byte on-demand limit"
    # Its own temporary name, so two people asking at once cannot write over each other.
    with tempfile.NamedTemporaryFile(dir=dest.parent, suffix=".tmp", delete=False) as handle:
        tmp_path = Path(handle.name)
        try:
            with client.stream("GET", url) as response:
                response.raise_for_status()
                if response.headers.get("content-type", "").startswith("text/html"):
                    raise DownloadError("The site answered with a web page, not the file")
                declared = response.headers.get("content-length", "")
                if declared.isdigit() and int(declared) > MAX_ONDEMAND_FILE_BYTES:
                    raise FileTooLargeError(too_large)
                written = 0
                for chunk in response.iter_bytes():
                    written += len(chunk)
                    if written > MAX_ONDEMAND_FILE_BYTES:
                        raise FileTooLargeError(too_large)
                    handle.write(chunk)
            handle.close()
            if written == 0:
                raise DownloadError("The file is empty")
            if dest.suffix.lower() == ".zip" and not zipfile.is_zipfile(tmp_path):
                raise DownloadError("The file is not a readable zip")
            tmp_path.chmod(0o644)
            tmp_path.replace(dest)
        except httpx.HTTPStatusError as exc:
            raise DownloadError(f"The site answered {exc.response.status_code}") from exc
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise DownloadError(f"The site did not answer: {exc}") from exc
        except OSError as exc:
            raise DownloadError(f"The file could not be saved: {exc}") from exc
        finally:
            tmp_path.unlink(missing_ok=True)
    return dest, written


def download_catalog_file(
    raw_url: str,
    dest_dir: Path,
    name: str,
    *,
    transport: httpx.BaseTransport | None = None,
) -> Path:
    """Download one catalog file into dest_dir and return where it is."""
    with _client(transport) as client:
        return _download(client, raw_url, dest_dir, name)[0]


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

    with _client(transport) as client:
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

            try:
                dest, written = _download(client, url, dest_dir, safe_name)
            except DownloadError as exc:
                failed_count += 1
                logger.warning(
                    "On-demand cache failed for asset %s %s: %s",
                    asset_id,
                    safe_name,
                    exc,
                )
                results.append({"name": safe_name, "status": "failed", "reason": str(exc)})
                continue
            cached_count += 1
            results.append(
                {
                    "name": safe_name,
                    "status": "downloaded",
                    "bytes": written,
                    "localPath": str(dest),
                }
            )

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
