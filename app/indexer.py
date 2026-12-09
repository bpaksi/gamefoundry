from __future__ import annotations

import argparse
import glob
import io
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import zstandard as zstd
from huggingface_hub import HfApi, snapshot_download

from app.config import DB_PATH, DEFAULT_OGA_REPOS
from app.db import replace_catalog

ProgressCallback = Callable[[str, dict[str, Any]], None]


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        if text.startswith("["):
            try:
                parsed = json.loads(text)
                if isinstance(parsed, list):
                    return parsed
            except json.JSONDecodeError:
                pass
        return [s.strip() for s in text.split(",") if s.strip()]
    return [value]


def _clean_str_list(value: Any) -> list[str]:
    result: list[str] = []
    for item in _as_list(value):
        if isinstance(item, dict):
            label = item.get("name") or item.get("title") or item.get("url")
            if label:
                result.append(str(label).strip())
        elif item is not None:
            s = str(item).strip()
            if s:
                result.append(s)
    return list(dict.fromkeys(result))


def normalize_record(raw: dict[str, Any], source_repo: str) -> dict[str, Any] | None:
    url = str(raw.get("url") or raw.get("page_url") or raw.get("link") or "").strip()
    if not url:
        return None

    title = str(raw.get("title") or raw.get("name") or "Untitled").strip()
    art_type = str(raw.get("art_type") or raw.get("type") or raw.get("category") or "Unknown").strip()
    author = str(raw.get("author") or raw.get("creator") or raw.get("submitted_by") or "").strip()
    description = str(raw.get("description") or raw.get("body") or "").strip()

    tags = _clean_str_list(raw.get("tags"))
    licenses = _clean_str_list(raw.get("licenses") or raw.get("license"))
    files = _as_list(raw.get("files"))
    previews = _clean_str_list(
        raw.get("preview_images") or raw.get("previews") or raw.get("images") or raw.get("thumbnails")
    )

    return {
        "url": url,
        "title": title,
        "art_type": art_type or "Unknown",
        "author": author,
        "description": description,
        "tags": tags,
        "licenses": licenses,
        "files": files,
        "preview_images": previews,
        "source_repo": source_repo,
    }


def discover_oga_repos(token: str | None = None) -> list[str]:
    """Query Hugging Face for all nyuuzyou/OpenGameArt-* datasets."""
    try:
        api = HfApi(token=token or os.environ.get("HF_TOKEN") or None)
        found = [
            ds.id
            for ds in api.list_datasets(author="nyuuzyou", search="OpenGameArt")
            if ds.id.startswith("nyuuzyou/OpenGameArt")
        ]
        if found:
            return sorted(set(found))
    except Exception as exc:
        print(f"[indexer] Repo discovery failed ({exc}); falling back to default repo list.")
    return list(DEFAULT_OGA_REPOS)


def _iter_metadata_rows(repo_dir: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    zst_files = sorted(glob.glob(f"{repo_dir}/**/*.jsonl.zst", recursive=True))
    for path in zst_files:
        with open(path, "rb") as fh:
            reader = zstd.ZstdDecompressor().stream_reader(fh)
            for line in io.TextIOWrapper(reader, encoding="utf-8", errors="replace"):
                line = line.strip()
                if line:
                    rows.append(json.loads(line))

    if rows:
        return rows

    jsonl_files = sorted(glob.glob(f"{repo_dir}/**/*.jsonl", recursive=True))
    for path in jsonl_files:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))

    if rows:
        return rows

    parquet_files = sorted(glob.glob(f"{repo_dir}/**/*.parquet", recursive=True))
    for path in parquet_files:
        table = pq.read_table(path)
        rows.extend(table.to_pylist())

    return rows


def run_index(
    repos: list[str] | None = None,
    discover: bool = True,
    db_path: Path = DB_PATH,
    progress: ProgressCallback | None = None,
) -> dict[str, Any]:
    token = os.environ.get("HF_TOKEN") or None

    if repos:
        target_repos = repos
    elif discover:
        if progress:
            progress("Discovering OpenGameArt datasets on Hugging Face...", {})
        target_repos = discover_oga_repos(token=token)
    else:
        target_repos = list(DEFAULT_OGA_REPOS)

    all_records: list[dict[str, Any]] = []
    repo_counts: dict[str, int] = {}

    for idx, repo in enumerate(target_repos, start=1):
        msg = f"[{idx}/{len(target_repos)}] Downloading metadata for {repo}..."
        print(f"[indexer] {msg}")
        if progress:
            progress(msg, {"current_repo": repo, "repo_index": idx, "repo_total": len(target_repos)})

        try:
            local_dir = snapshot_download(
                repo_id=repo,
                repo_type="dataset",
                allow_patterns=["*.jsonl.zst", "*.jsonl", "*.parquet", "README.md"],
                token=token,
            )
            raw_rows = _iter_metadata_rows(local_dir)
            count = 0
            for raw in raw_rows:
                rec = normalize_record(raw, source_repo=repo)
                if rec:
                    all_records.append(rec)
                    count += 1
            repo_counts[repo] = count
            print(f"[indexer] Loaded {count:,} metadata rows from {repo}")
        except Exception as exc:
            print(f"[indexer] Warning: failed to load {repo}: {exc}")
            repo_counts[repo] = 0

    if progress:
        progress(f"Writing {len(all_records):,} records into SQLite FTS5 index...", {"repo_counts": repo_counts})

    stats = replace_catalog(all_records, repos=target_repos, db_path=db_path)
    stats["repo_counts"] = repo_counts
    return stats


def _print_summary(stats: dict[str, Any]) -> None:
    print("\n=== OpenGameArt Catalog Summary ===")
    print(f"Total unique assets: {stats['total_assets']:,}")
    print(f"Repos indexed ({len(stats['repos'])}):")
    for repo in stats["repos"]:
        c = stats.get("repo_counts", {}).get(repo, 0)
        print(f"  - {repo}: {c:,} raw rows")

    print("\nArt Types:")
    for item in stats["art_types"]:
        print(f"  - {item['name']}: {item['count']:,}")

    print("\nLicenses:")
    for item in stats["licenses"][:20]:
        print(f"  - {item['name']}: {item['count']:,}")
    print("===================================\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch OpenGameArt metadata from Hugging Face into SQLite.")
    parser.add_argument("--repos", nargs="+", help="Explicit Hugging Face dataset repo IDs to index.")
    parser.add_argument(
        "--no-discover",
        action="store_true",
        help="Skip Hugging Face discovery and use only the default repo list.",
    )
    args = parser.parse_args()

    stats = run_index(repos=args.repos, discover=not args.no_discover)
    _print_summary(stats)


if __name__ == "__main__":
    main()
