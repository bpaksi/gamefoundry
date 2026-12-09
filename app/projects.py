from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml

from app.config import PROJECTS_DIR

DEFAULT_CONTEXT: dict[str, Any] = {
    "name": "",
    "genre": "",
    "art_style": "",
    "color_palette": "",
    "audio_vibe": "",
    "voice_direction": "",
    "allowed_licenses": ["CC0", "CC-BY 3.0", "CC-BY 4.0", "OGA-BY 3.0", "OGA-BY 4.0"],
    "negative_constraints": "",
    "pinned_assets": [],
}

TYPE_TO_KIND = {
    "portrait": "image",
    "painting": "image",
    "picture": "image",
    "image": "image",
    "sprite": "image",
    "texture": "image",
    "icon": "image",
    "cover": "image",
    "glow": "image",
    "sfx": "sfx",
    "sound": "sfx",
    "effect": "sfx",
    "line": "voice",
    "voice": "voice",
    "vo": "voice",
    "music": "music",
    "bgm": "music",
}


def _safe_segment(name: str, label: str = "name") -> str:
    if not name or "/" in name or "\\" in name or name in (".", "..") or name.startswith("."):
        raise ValueError(f"Invalid {label}: {name!r}")
    return name


def _safe_project_dir(name: str, projects_dir: Path = PROJECTS_DIR) -> Path:
    _safe_segment(name, "project name")
    root = projects_dir.resolve()
    target = (root / name).resolve()
    if target.parent != root or not target.is_dir():
        raise FileNotFoundError(f"Project not found: {name}")
    return target


def list_projects(projects_dir: Path = PROJECTS_DIR) -> list[dict[str, Any]]:
    if not projects_dir.exists() or not projects_dir.is_dir():
        return []
    results: list[dict[str, Any]] = []
    for entry in sorted(projects_dir.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        ctx_file = entry / ".gamefoundry" / "project.yaml"
        packs_dir = entry / "packs"
        pack_dirs = (
            [p for p in packs_dir.iterdir() if p.is_dir() and not p.name.startswith(".")]
            if packs_dir.is_dir()
            else []
        )
        results.append(
            {
                "name": entry.name,
                "has_context": ctx_file.is_file(),
                "is_git_repo": (entry / ".git").exists(),
                "has_packs": len(pack_dirs) > 0,
                "pack_count": len(pack_dirs) if pack_dirs else 1,
            }
        )
    return results


def list_packs(project_name: str, projects_dir: Path = PROJECTS_DIR) -> list[dict[str, Any]]:
    """Return individual packs if `<project>/packs/*` exists, else a single default set."""
    proj_dir = _safe_project_dir(project_name, projects_dir)
    packs_dir = proj_dir / "packs"

    if packs_dir.is_dir():
        pack_entries: list[dict[str, Any]] = []
        for sub in sorted(packs_dir.iterdir(), key=lambda p: p.name.lower()):
            if not sub.is_dir() or sub.name.startswith("."):
                continue
            pack_yaml = sub / "pack.yaml"
            title = sub.name
            tagline = ""
            if pack_yaml.is_file():
                try:
                    meta = yaml.safe_load(pack_yaml.read_text(encoding="utf-8")) or {}
                    if isinstance(meta, dict):
                        title = str(meta.get("title") or sub.name)
                        tagline = str(meta.get("tagline") or "")
                except Exception:
                    pass
            pack_entries.append(
                {
                    "id": sub.name,
                    "title": title,
                    "tagline": tagline,
                    "is_single_pack": False,
                    "has_pack_yaml": pack_yaml.is_file(),
                    "has_cast_yaml": (sub / "cast.yaml").is_file(),
                    "relative_root": f"packs/{sub.name}",
                }
            )
        if pack_entries:
            return pack_entries

    return [
        {
            "id": "default",
            "title": f"{project_name} Assets",
            "tagline": "Single asset set",
            "is_single_pack": True,
            "has_pack_yaml": (proj_dir / "pack.yaml").is_file(),
            "has_cast_yaml": (proj_dir / "cast.yaml").is_file(),
            "relative_root": ".",
        }
    ]


def _resolve_pack_root(proj_dir: Path, pack_id: str) -> tuple[Path, str]:
    _safe_segment(pack_id, "pack id")
    if pack_id == "default":
        return proj_dir, "."
    pack_dir = (proj_dir / "packs" / pack_id).resolve()
    if pack_dir.parent != (proj_dir / "packs").resolve() or not pack_dir.is_dir():
        raise FileNotFoundError(f"Pack not found: {pack_id}")
    return pack_dir, f"packs/{pack_id}"


def _normalize_kind(raw_type: str) -> str:
    key = (raw_type or "").strip().lower()
    return TYPE_TO_KIND.get(key, "image")


def _check_file_exists(base_dir: Path, rel_path: str) -> bool:
    if not rel_path:
        return False
    try:
        candidate = (base_dir / rel_path).resolve()
        candidate.relative_to(base_dir.resolve())
        return candidate.is_file()
    except Exception:
        return False


def _find_matching_asset_file(assets_dir: Path, asset_id: str) -> str | None:
    if not assets_dir.is_dir():
        return None
    for ext in (".webp", ".png", ".jpg", ".jpeg", ".m4a", ".wav", ".mp3", ".ogg"):
        candidate = assets_dir / f"{asset_id}{ext}"
        if candidate.is_file():
            return f"assets/{candidate.name}"
    return None


def _pack_tracker_file(proj_dir: Path, pack_id: str) -> Path:
    return proj_dir / ".gamefoundry" / "assets" / f"{pack_id}.yaml"


def _load_tracked_assets(proj_dir: Path, pack_id: str) -> list[dict[str, Any]]:
    tracker = _pack_tracker_file(proj_dir, pack_id)
    if not tracker.is_file():
        return []
    try:
        data = yaml.safe_load(tracker.read_text(encoding="utf-8")) or {}
        items = data.get("assets", []) if isinstance(data, dict) else []
        return [item for item in items if isinstance(item, dict) and item.get("id")]
    except Exception:
        return []


def _save_tracked_assets(proj_dir: Path, pack_id: str, items: list[dict[str, Any]]) -> None:
    tracker = _pack_tracker_file(proj_dir, pack_id)
    tracker.parent.mkdir(parents=True, exist_ok=True)
    tracker.write_text(
        yaml.safe_dump({"pack_id": pack_id, "assets": items}, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def list_pack_assets(
    project_name: str,
    pack_id: str = "default",
    projects_dir: Path = PROJECTS_DIR,
) -> dict[str, Any]:
    """Build unified asset inventory for a project + pack, checking on-disk existence."""
    proj_dir = _safe_project_dir(project_name, projects_dir)
    pack_root, rel_root = _resolve_pack_root(proj_dir, pack_id)
    assets_by_id: dict[str, dict[str, Any]] = {}

    # 1. Discover from pack.yaml if present
    pack_yaml = pack_root / "pack.yaml"
    if pack_yaml.is_file():
        try:
            meta = yaml.safe_load(pack_yaml.read_text(encoding="utf-8")) or {}
            if isinstance(meta, dict):
                cover = meta.get("cover")
                if isinstance(cover, str) and cover.strip():
                    exists = _check_file_exists(pack_root, cover)
                    assets_by_id["cover"] = {
                        "id": "cover",
                        "title": f"{meta.get('title') or pack_id} Cover Art",
                        "kind": "image",
                        "raw_type": "cover",
                        "target": "pack",
                        "path": cover,
                        "status": "final" if exists else "missing",
                        "file_exists": exists,
                        "source": "pack.yaml",
                        "notes": "",
                    }

                for entry in meta.get("assets") or []:
                    if not isinstance(entry, dict) or not entry.get("id"):
                        continue
                    aid = str(entry["id"])
                    raw_type = str(entry.get("type") or "image")
                    rel_path = str(entry.get("path") or "")
                    exists = _check_file_exists(pack_root, rel_path)
                    raw_status = str(entry.get("status") or ("final" if exists else "missing")).lower()
                    if raw_status not in ("missing", "draft", "final"):
                        raw_status = "draft" if exists else "missing"
                    assets_by_id[aid] = {
                        "id": aid,
                        "title": str(entry.get("title") or aid),
                        "kind": _normalize_kind(raw_type),
                        "raw_type": raw_type,
                        "target": str(entry.get("target") or ""),
                        "path": rel_path,
                        "status": raw_status,
                        "file_exists": exists,
                        "source": "pack.yaml",
                        "notes": str(entry.get("notes") or ""),
                    }
        except Exception:
            pass

    # 2. Discover character portraits & voices from cast.yaml if present
    cast_yaml = pack_root / "cast.yaml"
    if cast_yaml.is_file():
        try:
            cast_list = yaml.safe_load(cast_yaml.read_text(encoding="utf-8")) or []
            if isinstance(cast_list, list):
                pack_assets_dir = pack_root / "assets"
                for member in cast_list:
                    if not isinstance(member, dict) or not member.get("id"):
                        continue
                    cid = str(member["id"])
                    cname = str(member.get("name") or cid)
                    portrait_id = str(member.get("portrait") or f"por.{cid}")
                    if portrait_id not in assets_by_id:
                        found_path = _find_matching_asset_file(pack_assets_dir, portrait_id)
                        assets_by_id[portrait_id] = {
                            "id": portrait_id,
                            "title": f"{cname} Portrait",
                            "kind": "image",
                            "raw_type": "portrait",
                            "target": "cast",
                            "path": found_path or f"assets/{portrait_id}.webp",
                            "status": "final" if found_path else "missing",
                            "file_exists": bool(found_path),
                            "source": "cast.yaml",
                            "notes": "",
                        }
                    voice = member.get("voice")
                    if isinstance(voice, dict):
                        vid = f"voice.{cid}"
                        if vid not in assets_by_id:
                            audition = bool(voice.get("audition"))
                            style = str(voice.get("style") or "")
                            vname = str(voice.get("name") or "")
                            assets_by_id[vid] = {
                                "id": vid,
                                "title": f"{cname} Voice ({vname})" if vname else f"{cname} Voice",
                                "kind": "voice",
                                "raw_type": "voice",
                                "target": "cast",
                                "path": "",
                                "status": "draft" if audition else "final",
                                "file_exists": not audition,
                                "source": "cast.yaml",
                                "notes": style,
                            }
        except Exception:
            pass

    # 3. Merge tracked/custom assets from .gamefoundry/assets/<pack>.yaml
    for item in _load_tracked_assets(proj_dir, pack_id):
        aid = str(item["id"])
        rel_path = str(item.get("path") or "")
        exists = _check_file_exists(pack_root, rel_path) if rel_path else False
        if aid in assets_by_id:
            existing = assets_by_id[aid]
            if item.get("status") in ("missing", "draft", "final"):
                existing["status"] = item["status"]
            if item.get("notes"):
                existing["notes"] = str(item["notes"])
            if item.get("title"):
                existing["title"] = str(item["title"])
            if rel_path:
                existing["path"] = rel_path
                existing["file_exists"] = exists
        else:
            status = str(item.get("status") or ("final" if exists else "missing")).lower()
            if status not in ("missing", "draft", "final"):
                status = "missing"
            assets_by_id[aid] = {
                "id": aid,
                "title": str(item.get("title") or aid),
                "kind": _normalize_kind(str(item.get("kind") or "image")),
                "raw_type": str(item.get("kind") or "image"),
                "target": str(item.get("target") or ""),
                "path": rel_path,
                "status": status,
                "file_exists": exists,
                "source": "gamefoundry",
                "notes": str(item.get("notes") or ""),
            }

    items = list(assets_by_id.values())
    status_order = {"missing": 0, "draft": 1, "final": 2}
    items.sort(key=lambda x: (status_order.get(x["status"], 9), x["kind"], x["id"]))

    summary = {
        "total": len(items),
        "missing": sum(1 for x in items if x["status"] == "missing"),
        "draft": sum(1 for x in items if x["status"] == "draft"),
        "final": sum(1 for x in items if x["status"] == "final"),
        "exists_on_disk": sum(1 for x in items if x["file_exists"]),
    }

    return {
        "project": project_name,
        "pack_id": pack_id,
        "relative_root": rel_root,
        "summary": summary,
        "items": items,
    }


def upsert_pack_asset(
    project_name: str,
    pack_id: str,
    asset: dict[str, Any],
    projects_dir: Path = PROJECTS_DIR,
) -> dict[str, Any]:
    proj_dir = _safe_project_dir(project_name, projects_dir)
    _resolve_pack_root(proj_dir, pack_id)

    aid = str(asset.get("id") or "").strip() or _slugify(str(asset.get("title") or "asset"))
    tracked = _load_tracked_assets(proj_dir, pack_id)
    updated = False
    clean_entry = {
        "id": aid,
        "title": str(asset.get("title") or aid).strip(),
        "kind": _normalize_kind(str(asset.get("kind") or "image")),
        "path": str(asset.get("path") or "").strip(),
        "status": str(asset.get("status") or "missing").lower(),
        "notes": str(asset.get("notes") or "").strip(),
    }
    if clean_entry["status"] not in ("missing", "draft", "final"):
        clean_entry["status"] = "missing"

    for idx, existing in enumerate(tracked):
        if str(existing.get("id")) == aid:
            merged = dict(existing)
            merged.update({k: v for k, v in clean_entry.items() if v != "" or k in ("notes", "path")})
            tracked[idx] = merged
            updated = True
            break

    if not updated:
        tracked.append(clean_entry)

    _save_tracked_assets(proj_dir, pack_id, tracked)
    return list_pack_assets(project_name, pack_id, projects_dir)


def delete_pack_asset(
    project_name: str,
    pack_id: str,
    asset_id: str,
    projects_dir: Path = PROJECTS_DIR,
) -> dict[str, Any]:
    proj_dir = _safe_project_dir(project_name, projects_dir)
    _resolve_pack_root(proj_dir, pack_id)
    tracked = [x for x in _load_tracked_assets(proj_dir, pack_id) if str(x.get("id")) != asset_id]
    _save_tracked_assets(proj_dir, pack_id, tracked)
    return list_pack_assets(project_name, pack_id, projects_dir)


def load_project_context(name: str, projects_dir: Path = PROJECTS_DIR) -> dict[str, Any]:
    proj_dir = _safe_project_dir(name, projects_dir)
    ctx_file = proj_dir / ".gamefoundry" / "project.yaml"
    data = dict(DEFAULT_CONTEXT)
    data["name"] = name
    if ctx_file.is_file():
        loaded = yaml.safe_load(ctx_file.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            data.update(loaded)
            data["name"] = data.get("name") or name
    return data


def save_project_context(
    name: str,
    context: dict[str, Any],
    projects_dir: Path = PROJECTS_DIR,
) -> dict[str, Any]:
    proj_dir = _safe_project_dir(name, projects_dir)
    gf_dir = proj_dir / ".gamefoundry"
    gf_dir.mkdir(parents=True, exist_ok=True)
    ctx_file = gf_dir / "project.yaml"

    merged = dict(DEFAULT_CONTEXT)
    merged.update(context)
    merged["name"] = merged.get("name") or name

    ctx_file.write_text(
        yaml.safe_dump(merged, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return merged


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "new-asset"


def build_prompt_pack(
    asset_kind: str,
    idea: str,
    context: dict[str, Any] | None = None,
    references: list[dict[str, Any]] | None = None,
    asset_id: str | None = None,
) -> dict[str, Any]:
    """Generate a zero-cost Prompt + Reference Pack and an asset-studio job snippet."""
    ctx = context or {}
    refs = references or []
    slug = _slugify(idea)
    resolved_id = (asset_id or "").strip()

    ref_lines = []
    for i, r in enumerate(refs, start=1):
        lics = ", ".join(r.get("licenses") or ["Check OGA page"])
        ref_lines.append(
            f"{i}. {r.get('title', 'Untitled')} ({r.get('art_type', 'Asset')}) — {r.get('url', '')} "
            f"[Author: {r.get('author') or 'Unknown'} | Licenses: {lics}]"
        )

    ref_block = (
        "\n".join(ref_lines)
        if ref_lines
        else "(None selected — attach 1–2 OpenGameArt references for tighter style matching.)"
    )

    if asset_kind == "image":
        parts = [f"Create a game asset: {idea}."]
        if ctx.get("genre"):
            parts.append(f"Game genre/world: {ctx['genre']}.")
        if ctx.get("art_style"):
            parts.append(f"Art style: {ctx['art_style']}.")
        if ctx.get("color_palette"):
            parts.append(f"Color palette: {ctx['color_palette']}.")
        if refs:
            parts.append(
                "Match the visual aesthetic, lighting, and proportions of the attached reference image(s) "
                "without copying them verbatim."
            )
        if ctx.get("negative_constraints"):
            parts.append(f"Avoid: {ctx['negative_constraints']}.")

        prompt = "\n".join(parts)
        instructions = (
            "Paste this prompt into Gemini Pro (Nano Banana) and attach preview image(s) "
            "from the OpenGameArt reference link(s) below."
        )
        asset_job_snippet = {
            "id": resolved_id or f"picture.{slug}",
            "kind": "painting",
            "profiles": ["dashboard"],
            "prompt": f"{idea}" + (f", {ctx['art_style']}" if ctx.get("art_style") else ""),
        }
    elif asset_kind in ("sfx", "music"):
        parts = [
            f"{'Music' if asset_kind == 'music' else 'Sound effect'} brief: {idea}",
            f"Audio aesthetic: {ctx.get('audio_vibe') or 'Clean, game-ready Foley with clear transient and minimal tail.'}",
            "Suggested layers:",
            "- Transient / attack: sharp initial impact or trigger",
            "- Body: core material resonance matching the object/environment",
            "- Tail: short decay suitable for in-game playback (no long reverb wash unless ambient)",
        ]
        if ctx.get("negative_constraints"):
            parts.append(f"Avoid: {ctx['negative_constraints']}.")
        prompt = "\n".join(parts)
        instructions = (
            "Preview the OpenGameArt audio reference(s) below first—you may be able to use or trim/pitch-shift "
            "a CC0/CC-BY sample directly. Otherwise, paste this brief into an audio generator or Gemini to refine."
        )
        asset_job_snippet = {
            "id": resolved_id or f"sound.{slug}",
            "kind": "music" if asset_kind == "music" else "effect",
            "source": f"sfx/{slug}.wav",
        }
    else:  # voice
        parts = [
            f"Character / voice concept: {idea}",
            f"World / genre: {ctx.get('genre') or 'Not specified'}",
            f"Voice direction: {ctx.get('voice_direction') or 'Grounded, expressive game dialogue'}",
            "Generate 3 short audition lines (neutral, tense, triumphant) with pacing and pause cues like [pause 0.4].",
        ]
        if ctx.get("negative_constraints"):
            parts.append(f"Avoid: {ctx['negative_constraints']}.")
        prompt = "\n".join(parts)
        instructions = (
            "Paste into Gemini Pro to draft character lines & delivery notes, then move the chosen voice "
            "and lines into your asset-job.json for asset-studio TTS rendering."
        )
        asset_job_snippet = {
            "id": resolved_id or slug,
            "name": idea,
            "voice": {
                "provider": "gemini-tts",
                "voiceId": "Charon",
                "style": ctx.get("voice_direction") or "grounded, expressive",
            },
            "moods": ["neutral", "friendly", "angry"],
        }

    full_markdown = (
        f"## Prompt ({asset_kind.upper()})\n\n"
        f"{prompt}\n\n"
        f"## OpenGameArt References\n\n"
        f"{ref_block}\n\n"
        f"## asset-studio Snippet (`asset-job.json`)\n\n"
        f"```json\n{json.dumps(asset_job_snippet, indent=2)}\n```\n"
    )

    return {
        "asset_kind": asset_kind,
        "instructions": instructions,
        "prompt": prompt,
        "references": refs,
        "asset_job_snippet": asset_job_snippet,
        "markdown": full_markdown,
    }
