from __future__ import annotations

import json

from src.config import load_settings
from src.model.presets import DEFAULT_PRESETS, build_presets, resolve_model_request


def test_default_presets_present() -> None:
    presets = build_presets()
    assert "gameart-prompt" in presets
    assert "gameart-vision" in presets
    assert "gameart-critique" in presets
    assert "gameart-research" in presets
    default_prompt = DEFAULT_PRESETS["gameart-prompt"]
    assert presets["gameart-prompt"].upstream_model == default_prompt.upstream_model
    assert presets["gameart-vision"].system_prompt
    assert presets["gameart-research"].system_prompt


def test_env_overrides_individual_and_json() -> None:
    settings = load_settings(
        {
            "DATA_DIR": "/tmp/gamefoundry-test",
            "GAMEART_PROMPT_MODEL": "qwen2.5:14b",
            "MODEL_ALIAS_GAMEART_VISION": "llava:13b",
            "GAMEFOUNDRY_MODEL_ALIASES": json.dumps(
                {
                    "gameart-critique": {
                        "model": "mistral-nemo",
                        "system_prompt": "Custom critique prompt.",
                        "description": "Custom critique preset.",
                    },
                    "gameart-pixel": {
                        "model": "qwen2.5:7b",
                        "system_prompt": "Focus on pixel-art readability.",
                    },
                }
            ),
        }
    )
    presets = build_presets(settings=settings)
    assert presets["gameart-prompt"].upstream_model == "qwen2.5:14b"
    assert (
        presets["gameart-prompt"].system_prompt
        == DEFAULT_PRESETS["gameart-prompt"].system_prompt
    )
    assert presets["gameart-vision"].upstream_model == "llava:13b"
    assert presets["gameart-critique"].upstream_model == "mistral-nemo"
    assert presets["gameart-critique"].system_prompt == "Custom critique prompt."
    assert presets["gameart-pixel"].upstream_model == "qwen2.5:7b"
    assert presets["gameart-pixel"].system_prompt == "Focus on pixel-art readability."


def test_json_string_shorthand_and_invalid_json_fallback() -> None:
    presets = build_presets(
        env={
            "MODEL_PRESETS_JSON": json.dumps({"gameart-prompt": "mlx-community/Llama-3.2-3B"}),
        }
    )
    assert presets["gameart-prompt"].upstream_model == "mlx-community/Llama-3.2-3B"
    assert (
        presets["gameart-prompt"].system_prompt
        == DEFAULT_PRESETS["gameart-prompt"].system_prompt
    )

    fallback = build_presets(env={"GAMEFOUNDRY_MODEL_ALIASES": "{not-valid-json"})
    assert fallback == DEFAULT_PRESETS


def test_resolve_raw_model_passthrough() -> None:
    original = [{"role": "user", "content": "Hello"}]
    resolved = resolve_model_request("qwen2.5:7b", original, DEFAULT_PRESETS)
    assert resolved.requested_model == "qwen2.5:7b"
    assert resolved.upstream_model == "qwen2.5:7b"
    assert resolved.preset is None
    assert resolved.messages == original
    assert resolved.messages is not original


def test_resolve_alias_prepends_system_prompt_when_missing() -> None:
    original = [{"role": "user", "content": "Design an isometric forest tileset prompt."}]
    resolved = resolve_model_request("gameart-prompt", original, DEFAULT_PRESETS)
    assert resolved.upstream_model == DEFAULT_PRESETS["gameart-prompt"].upstream_model
    assert resolved.preset is DEFAULT_PRESETS["gameart-prompt"]
    assert len(resolved.messages) == 2
    assert resolved.messages[0] == {
        "role": "system",
        "content": DEFAULT_PRESETS["gameart-prompt"].system_prompt,
    }
    assert resolved.messages[1] == original[0]
    # Ensure input messages were not mutated
    assert len(original) == 1


def test_resolve_alias_preserves_existing_system_message() -> None:
    original = [
        {"role": "system", "content": "Return JSON with keys: prompt, palette."},
        {"role": "user", "content": "Sci-fi modular corridor props."},
    ]
    resolved = resolve_model_request("gameart-prompt", original, DEFAULT_PRESETS)
    assert len(resolved.messages) == 2
    assert resolved.messages[0]["role"] == "system"
    content = resolved.messages[0]["content"]
    assert content.startswith(DEFAULT_PRESETS["gameart-prompt"].system_prompt)
    assert "Return JSON with keys: prompt, palette." in content
    # Original dict untouched
    assert original[0]["content"] == "Return JSON with keys: prompt, palette."


def test_resolve_alias_preserves_multimodal_system_message() -> None:
    original = [
        {"role": "system", "content": [{"type": "text", "text": "Be concise."}]},
        {"role": "user", "content": "Critique this silhouette."},
    ]
    resolved = resolve_model_request("gameart-vision", original, DEFAULT_PRESETS)
    assert len(resolved.messages) == 3
    assert resolved.messages[0] == {
        "role": "system",
        "content": DEFAULT_PRESETS["gameart-vision"].system_prompt,
    }
    assert resolved.messages[1] == original[0]
