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


def _safe_project_dir(name: str, projects_dir: Path = PROJECTS_DIR) -> Path:
    if not name or "/" in name or "\\" in name or name in (".", "..") or name.startswith("."):
        raise ValueError(f"Invalid project name: {name!r}")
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
        results.append(
            {
                "name": entry.name,
                "has_context": ctx_file.is_file(),
                "is_git_repo": (entry / ".git").exists(),
            }
        )
    return results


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
) -> dict[str, Any]:
    """Generate a zero-cost Prompt + Reference Pack and an asset-studio job snippet."""
    ctx = context or {}
    refs = references or []
    slug = _slugify(idea)

    ref_lines = []
    for i, r in enumerate(refs, start=1):
        lics = ", ".join(r.get("licenses") or ["Check OGA page"])
        ref_lines.append(
            f"{i}. {r.get('title', 'Untitled')} ({r.get('art_type', 'Asset')}) — {r.get('url', '')} "
            f"[Author: {r.get('author') or 'Unknown'} | Licenses: {lics}]"
        )

    ref_block = "\n".join(ref_lines) if ref_lines else "(None selected — attach 1–2 OpenGameArt references for tighter style matching.)"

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
            "id": f"picture.{slug}",
            "kind": "painting",
            "profiles": ["dashboard"],
            "prompt": f"{idea}" + (f", {ctx['art_style']}" if ctx.get("art_style") else ""),
        }
    elif asset_kind == "sfx":
        parts = [
            f"Sound effect brief: {idea}",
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
            "Preview the OpenGameArt SFX reference(s) below first—you may be able to use or trim/pitch-shift "
            "a CC0/CC-BY sample directly. Otherwise, paste this brief into an SFX generator or Gemini to refine."
        )
        asset_job_snippet = {
            "id": f"sound.{slug}",
            "kind": "effect",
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
            "id": slug,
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
