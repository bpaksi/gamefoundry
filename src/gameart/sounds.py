"""Play one catalog sound at a time, including sounds packed inside a zip (#27)."""

from __future__ import annotations

import hashlib
import json
import logging
import tempfile
import zipfile
import zlib
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from tinytag import TinyTag, TinyTagException

from src.config import Settings
from src.gameart.cache import guess_media_type, resolve_cached_file, validate_file_name
from src.gameart.db import (
    AssetNotFoundError,
    CachedFileNotFoundError,
    GameArtError,
    InvalidFilePathError,
    open_readonly_db,
)
from src.gameart.ondemand import (
    MAX_ONDEMAND_FILE_BYTES,
    DownloadError,
    FileTooLargeError,
    download_catalog_file,
)
from src.gameart.sound_search import describe

logger = logging.getLogger(__name__)

SOUND_SUFFIXES = frozenset({".ogg", ".oga", ".mp3", ".wav", ".flac", ".m4a", ".aac", ".opus"})
OTHER_ARCHIVES = frozenset({".7z", ".rar", ".gz", ".tgz", ".tar", ".bz2", ".xz"})
MAX_ARCHIVE_ENTRIES = 5000
UNPACKED_DIR = ".unpacked"
_READ_CHUNK = 256 * 1024


class SoundError(GameArtError):
    """A sound that cannot be played, with the HTTP status that says why."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _suffix(name: str) -> str:
    return Path(name).suffix.lower()


def _catalog_files(settings: Settings, asset_id: int) -> dict[str, dict[str, Any]]:
    """The files the catalog lists for an asset, by name."""
    with open_readonly_db(settings.db_path) as conn:
        row = conn.execute("SELECT files_json FROM assets WHERE id = ?", (asset_id,)).fetchone()
    if row is None:
        raise AssetNotFoundError(f"Asset {asset_id} not found")
    try:
        entries = json.loads(row["files_json"] or "[]")
    except json.JSONDecodeError:
        logger.warning("Asset %s has an unreadable file list", asset_id)
        entries = []
    files: dict[str, dict[str, Any]] = {}
    for entry in entries if isinstance(entries, list) else []:
        name = str(entry.get("name") or "").strip() if isinstance(entry, dict) else ""
        if name:
            files.setdefault(name, entry)
    return files


def _cached(settings: Settings, asset_id: int, name: str) -> Path | None:
    return resolve_cached_file(settings.hf_cache_dir, asset_id, name, allowed_names={name})


def _local_file(
    settings: Settings,
    asset_id: int,
    name: str,
    files: dict[str, dict[str, Any]],
    *,
    fetch: bool,
    transport: httpx.BaseTransport | None,
) -> Path:
    """The cached copy of one listed file, downloading that file alone when `fetch` allows it."""
    safe_name = validate_file_name(name)
    if safe_name not in files:
        raise CachedFileNotFoundError(f"File '{safe_name}' is not listed on asset {asset_id}")
    found = _cached(settings, asset_id, safe_name)
    if found is not None:
        return found
    if not fetch:
        raise CachedFileNotFoundError(
            f"File '{safe_name}' for asset {asset_id} is not cached locally"
        )
    if not settings.ondemand_cache:
        raise SoundError(503, "On-demand catalog cache is disabled")
    dest_dir = settings.hf_cache_dir / "assets" / str(asset_id)
    try:
        return download_catalog_file(
            str(files[safe_name].get("url") or ""), dest_dir, safe_name, transport=transport
        )
    except FileTooLargeError as exc:
        raise SoundError(413, f"'{safe_name}' is too large: {exc}") from exc
    except DownloadError as exc:
        logger.warning("Could not fetch asset %s '%s': %s", asset_id, safe_name, exc)
        raise SoundError(502, f"'{safe_name}' could not be fetched: {exc}") from exc


def _sounds_in(archive: Path, name: str) -> list[zipfile.ZipInfo]:
    """The sounds in a zip, from its index alone. Nothing is unpacked."""
    try:
        with zipfile.ZipFile(archive) as opened:
            entries = opened.infolist()
    except (zipfile.BadZipFile, NotImplementedError, OSError, ValueError) as exc:
        logger.warning("Unreadable zip %s: %s", archive, exc)
        raise SoundError(422, f"'{name}' is not a readable zip") from exc
    if len(entries) > MAX_ARCHIVE_ENTRIES:
        raise SoundError(413, f"'{name}' holds more than {MAX_ARCHIVE_ENTRIES} files")
    return [
        entry
        for entry in entries
        if not entry.is_dir()
        and _suffix(entry.filename) in SOUND_SUFFIXES
        and not entry.filename.startswith("__MACOSX/")
        and not Path(entry.filename).name.startswith("._")
    ]


def _unpacked_path(settings: Settings, asset_id: int, archive: str, member: str) -> Path:
    # Named by a hash, so nothing in a zip can choose where it lands.
    digest = hashlib.sha256(f"{archive}\0{member}".encode("utf-8", "surrogatepass")).hexdigest()
    root = settings.hf_cache_dir / "assets" / str(asset_id) / UNPACKED_DIR
    return root / f"{digest}{_suffix(member)}"


def _unpack(archive: Path, entry: zipfile.ZipInfo, dest: Path) -> None:
    """Unpack one entry. Its size is counted while reading, since a zip can lie about it."""
    title = Path(entry.filename).name
    limit = MAX_ONDEMAND_FILE_BYTES
    if entry.flag_bits & 0x1:
        raise SoundError(422, f"'{title}' is locked with a password")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, suffix=".tmp", delete=False) as handle:
        tmp_path = Path(handle.name)
        try:
            written = 0
            with zipfile.ZipFile(archive) as opened, opened.open(entry) as source:
                while chunk := source.read(_READ_CHUNK):
                    written += len(chunk)
                    if written > limit:
                        raise SoundError(413, f"'{title}' is larger than {limit} bytes unpacked")
                    handle.write(chunk)
            handle.close()
            tmp_path.chmod(0o644)
            tmp_path.replace(dest)
        except (
            zipfile.BadZipFile,
            zlib.error,
            EOFError,
            NotImplementedError,
            RuntimeError,
            OSError,
        ) as exc:
            logger.warning("Could not unpack %s from %s: %s", entry.filename, archive, exc)
            raise SoundError(422, f"'{title}' could not be unpacked") from exc
        finally:
            tmp_path.unlink(missing_ok=True)


def sound_file(
    settings: Settings,
    asset_id: int,
    name: str,
    *,
    member: str | None = None,
    fetch: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> tuple[Path, str, str]:
    """One playable sound: its path, media type and own name.

    `member` names a sound inside the zip `name`. `fetch` allows downloading `name`, and only it.
    """
    files = _catalog_files(settings, asset_id)
    safe_name = validate_file_name(name)
    suffix = _suffix(safe_name)

    if member is None:
        if suffix not in SOUND_SUFFIXES:
            raise SoundError(415, f"'{safe_name}' is not a sound")
        path = _local_file(settings, asset_id, safe_name, files, fetch=fetch, transport=transport)
        return path, guess_media_type(safe_name), Path(safe_name).name

    if suffix != ".zip":
        raise SoundError(415, f"'{safe_name}' cannot be opened; only zip archives can")
    archive = _local_file(settings, asset_id, safe_name, files, fetch=fetch, transport=transport)
    entry = next((e for e in _sounds_in(archive, safe_name) if e.filename == member), None)
    if entry is None:
        raise CachedFileNotFoundError(f"'{safe_name}' has no sound named '{member}'")
    dest = _unpacked_path(settings, asset_id, safe_name, member)
    if not dest.is_file():
        _unpack(archive, entry, dest)
    return dest, guess_media_type(member), Path(member).name


def sound_seconds(path: Path | None) -> float | None:
    """A cached sound's length, or None when it is not here or its header cannot be read."""
    if path is None:
        return None
    try:
        duration = TinyTag.get(path, tags=False).duration
    except (TinyTagException, OSError, ValueError, ArithmeticError, LookupError) as exc:
        logger.info("No length for %s: %s", path, exc)
        return None
    return round(duration, 2) if duration else None


def sound_summary(settings: Settings, asset: dict[str, Any]) -> dict[str, Any]:
    """What a search says about a sound: its first playable file, without opening or fetching."""
    names = [file["name"] for file in asset["files"]]
    first = next((file for file in asset["files"] if _suffix(file["name"]) in SOUND_SUFFIXES), None)
    here = _cached(settings, asset["id"], first["name"]) if first and first["cached"] else None
    return describe(
        asset,
        playable=first is not None and (here is not None or settings.ondemand_cache),
        packed=first is None and any(_suffix(name) == ".zip" for name in names),
        size=(first["size"] or None) if first else None,
        seconds=sound_seconds(here),
    )


def list_sounds(
    settings: Settings,
    asset_id: int,
    *,
    open_archive: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Every sound an asset offers. `open_archive` downloads that one zip to look inside it."""
    files = _catalog_files(settings, asset_id)
    if open_archive is not None:
        opened_name = validate_file_name(open_archive)
        if _suffix(opened_name) != ".zip":
            raise SoundError(415, f"'{opened_name}' cannot be opened; only zip archives can")
        opened = _local_file(
            settings, asset_id, opened_name, files, fetch=True, transport=transport
        )
        _sounds_in(opened, opened_name)  # A zip asked for by name says what is wrong with it.

    sounds: list[dict[str, Any]] = []
    archives: list[dict[str, Any]] = []
    for name, entry in files.items():
        suffix = _suffix(name)
        size = str(entry.get("size") or "").strip()
        url = f"/api/art/assets/{asset_id}/files/{quote(name, safe='/')}"
        try:
            cached = _cached(settings, asset_id, name)
        except InvalidFilePathError as exc:
            logger.warning("Asset %s lists an unusable file name: %s", asset_id, exc)
            continue
        if suffix in SOUND_SUFFIXES:
            sounds.append(
                {
                    "name": name,
                    "archive": None,
                    "size": size,
                    "mediaType": guess_media_type(name),
                    "cached": cached is not None,
                    "seconds": sound_seconds(cached),
                    "streamUrl": f"{url}?fetch=true",
                }
            )
        elif suffix in OTHER_ARCHIVES:
            archives.append(
                {
                    "name": name,
                    "size": size,
                    "state": "unsupported",
                    "reason": "Only zip archives can be opened",
                }
            )
        elif suffix == ".zip" and cached is None:
            archives.append({"name": name, "size": size, "state": "closed", "reason": None})
        elif suffix == ".zip" and cached is not None:
            try:
                members = _sounds_in(cached, name)
            except SoundError as exc:
                archives.append(
                    {"name": name, "size": size, "state": "unreadable", "reason": str(exc)}
                )
                continue
            archives.append({"name": name, "size": size, "state": "open", "reason": None})
            for info in members:
                unpacked = _unpacked_path(settings, asset_id, name, info.filename)
                here = unpacked if unpacked.is_file() else None
                sounds.append(
                    {
                        "name": info.filename,
                        "archive": name,
                        "size": f"{info.file_size / 1024:.1f} Kb",
                        "mediaType": guess_media_type(info.filename),
                        "cached": here is not None,
                        "seconds": sound_seconds(here),
                        "streamUrl": f"{url}?member={quote(info.filename, safe='')}&fetch=true",
                    }
                )
    return {"assetId": asset_id, "sounds": sounds, "archives": archives}
