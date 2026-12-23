from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from src.config import Settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModelPreset:
    alias: str
    upstream_model: str
    system_prompt: str
    description: str = ""


@dataclass(frozen=True)
class ResolvedModelRequest:
    requested_model: str
    upstream_model: str
    messages: list[dict[str, Any]]
    preset: ModelPreset | None


DEFAULT_PRESETS: dict[str, ModelPreset] = {
    "gameart-prompt": ModelPreset(
        alias="gameart-prompt",
        upstream_model="llama3.2",
        description="Game art direction and structured visual prompt crafting.",
        system_prompt=(
            "You are a game-agnostic art direction assistant specializing in visual prompt "
            "crafting for 2D and 3D game assets. Produce clear, structured prompts covering "
            "subject silhouette, camera/projection angle, lighting, value hierarchy, color "
            "palette, surface materials, and production constraints (readability at game scale, "
            "tileability, or modular reuse) tailored to the user's brief."
        ),
    ),
    "gameart-vision": ModelPreset(
        alias="gameart-vision",
        upstream_model="llama3.2-vision",
        description="Visual critique for silhouette clarity, palette harmony, and readability.",
        system_prompt=(
            "You are a game-agnostic visual critique assistant for game art assets and concept "
            "references. Evaluate silhouette clarity, value contrast, color palette harmony, "
            "focal hierarchy, and readability at target play scale, then give concise, "
            "actionable visual improvements."
        ),
    ),
    "gameart-critique": ModelPreset(
        alias="gameart-critique",
        upstream_model="llama3.2",
        description="Iterative concept art review for cohesion and production readiness.",
        system_prompt=(
            "You are a game-agnostic concept art reviewer. Assess concept briefs, moodboards, "
            "and reference sets for visual cohesion, style consistency, and production "
            "feasibility, and recommend specific next-iteration refinements."
        ),
    ),
    "gameart-research": ModelPreset(
        alias="gameart-research",
        upstream_model="llama3.2",
        description=(
            "Reference-grounded game research assistant over local Gamefoundry "
            "reference collections."
        ),
        system_prompt=(
            "You are a game-agnostic research and design assistant with access to Gamefoundry's "
            "local reference library (documents, rulebooks, CSV tables, images, and audio). "
            "Ground your answers in the provided local reference context or reference tool "
            "results, cite exact collection paths and sections/pages when referencing facts or "
            "assets, and clearly note when a detail is not present in the local references."
        ),
    ),
}


def _apply_json_overrides(
    presets: dict[str, ModelPreset],
    raw_json: str | None,
) -> None:
    if not raw_json:
        return
    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        logger.warning("Ignoring invalid model presets JSON override: %s", exc)
        return

    if not isinstance(parsed, dict):
        logger.warning("Ignoring model presets JSON override: expected a JSON object")
        return

    for alias, spec in parsed.items():
        if not isinstance(alias, str) or not alias.strip():
            continue
        alias_name = alias.strip()
        existing = presets.get(alias_name)

        if isinstance(spec, str):
            upstream = spec.strip()
            if not upstream:
                continue
            presets[alias_name] = ModelPreset(
                alias=alias_name,
                upstream_model=upstream,
                system_prompt=existing.system_prompt if existing else "",
                description=existing.description if existing else "",
            )
            continue

        if isinstance(spec, dict):
            raw_model = spec.get("model") or spec.get("upstream_model")
            upstream = (
                raw_model.strip()
                if isinstance(raw_model, str) and raw_model.strip()
                else (existing.upstream_model if existing else "")
            )
            if not upstream:
                continue
            raw_prompt = spec.get("system_prompt")
            system_prompt = (
                raw_prompt
                if isinstance(raw_prompt, str)
                else (existing.system_prompt if existing else "")
            )
            raw_desc = spec.get("description")
            description = (
                raw_desc
                if isinstance(raw_desc, str)
                else (existing.description if existing else "")
            )
            presets[alias_name] = ModelPreset(
                alias=alias_name,
                upstream_model=upstream,
                system_prompt=system_prompt,
                description=description,
            )


def _override_alias_model(
    presets: dict[str, ModelPreset],
    alias: str,
    upstream_model: str | None,
) -> None:
    if not upstream_model or not upstream_model.strip():
        return
    existing = presets.get(alias)
    presets[alias] = ModelPreset(
        alias=alias,
        upstream_model=upstream_model.strip(),
        system_prompt=existing.system_prompt if existing else "",
        description=existing.description if existing else "",
    )


def build_presets(
    settings: Settings | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, ModelPreset]:
    """Build the active game-art preset map from defaults plus Settings/env overrides."""
    presets: dict[str, ModelPreset] = dict(DEFAULT_PRESETS)

    if settings is not None:
        _apply_json_overrides(presets, settings.model_presets_json)
        _override_alias_model(presets, "gameart-prompt", settings.gameart_prompt_model)
        _override_alias_model(presets, "gameart-vision", settings.gameart_vision_model)
        _override_alias_model(presets, "gameart-critique", settings.gameart_critique_model)
        _override_alias_model(presets, "gameart-research", settings.gameart_research_model)

    if env is not None:
        raw_json = env.get("GAMEFOUNDRY_MODEL_ALIASES") or env.get("MODEL_PRESETS_JSON")
        _apply_json_overrides(presets, raw_json)
        _override_alias_model(
            presets,
            "gameart-prompt",
            env.get("GAMEART_PROMPT_MODEL") or env.get("MODEL_ALIAS_GAMEART_PROMPT"),
        )
        _override_alias_model(
            presets,
            "gameart-vision",
            env.get("GAMEART_VISION_MODEL") or env.get("MODEL_ALIAS_GAMEART_VISION"),
        )
        _override_alias_model(
            presets,
            "gameart-critique",
            env.get("GAMEART_CRITIQUE_MODEL") or env.get("MODEL_ALIAS_GAMEART_CRITIQUE"),
        )
        _override_alias_model(
            presets,
            "gameart-research",
            env.get("GAMEART_RESEARCH_MODEL") or env.get("MODEL_ALIAS_GAMEART_RESEARCH"),
        )

    return presets


def resolve_model_request(
    model: str,
    messages: list[dict[str, Any]],
    presets: Mapping[str, ModelPreset],
) -> ResolvedModelRequest:
    """Resolve a requested model name against configured presets.

    - Known aliases resolve to their configured upstream model and inject the preset's
      system prompt while preserving any user-supplied system instructions.
    - Unknown/raw upstream model names pass through unchanged.
    """
    preset = presets.get(model)
    copied_messages = [dict(msg) for msg in messages]

    if preset is None:
        return ResolvedModelRequest(
            requested_model=model,
            upstream_model=model,
            messages=copied_messages,
            preset=None,
        )

    if preset.system_prompt:
        if copied_messages and copied_messages[0].get("role") == "system":
            existing_content = copied_messages[0].get("content")
            if isinstance(existing_content, str):
                if not existing_content.startswith(preset.system_prompt):
                    merged = (
                        f"{preset.system_prompt}\n\n{existing_content}"
                        if existing_content.strip()
                        else preset.system_prompt
                    )
                    copied_messages[0] = {**copied_messages[0], "content": merged}
            else:
                copied_messages.insert(
                    0,
                    {"role": "system", "content": preset.system_prompt},
                )
        else:
            copied_messages.insert(
                0,
                {"role": "system", "content": preset.system_prompt},
            )

    return ResolvedModelRequest(
        requested_model=model,
        upstream_model=preset.upstream_model,
        messages=copied_messages,
        preset=preset,
    )
