from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MODEL_HOST_URL = "http://localhost:11434/v1"
DEFAULT_MODEL_HOST_TIMEOUT = 30.0
DEFAULT_MODEL_HOST_HEALTH_TIMEOUT = 2.0


def _parse_positive_float(raw: str | None, default: float) -> float:
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw.strip())
    except ValueError:
        return default
    return value if value > 0 else default


def _first_non_empty(source: Mapping[str, str], *keys: str) -> str | None:
    for key in keys:
        raw = source.get(key)
        if raw is not None and raw.strip():
            return raw.strip()
    return None


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    db_path: Path
    hf_cache_dir: Path
    model_host_url: str
    model_host_timeout: float = DEFAULT_MODEL_HOST_TIMEOUT
    model_host_health_timeout: float = DEFAULT_MODEL_HOST_HEALTH_TIMEOUT
    gameart_prompt_model: str | None = None
    gameart_vision_model: str | None = None
    gameart_critique_model: str | None = None
    model_presets_json: str | None = None


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    source = os.environ if env is None else env
    data_dir = Path(source.get("DATA_DIR", "/data")).expanduser().resolve()
    hf_cache_raw = source.get("HF_HOME")
    hf_cache_dir = (
        Path(hf_cache_raw).expanduser().resolve()
        if hf_cache_raw
        else (data_dir / "hf_cache")
    )
    model_host_url = (
        source.get("MODEL_HOST_URL", DEFAULT_MODEL_HOST_URL).strip().rstrip("/")
        or DEFAULT_MODEL_HOST_URL
    )
    model_host_timeout = _parse_positive_float(
        source.get("MODEL_HOST_TIMEOUT"),
        DEFAULT_MODEL_HOST_TIMEOUT,
    )
    model_host_health_timeout = _parse_positive_float(
        source.get("MODEL_HOST_HEALTH_TIMEOUT"),
        DEFAULT_MODEL_HOST_HEALTH_TIMEOUT,
    )
    return Settings(
        data_dir=data_dir,
        db_path=data_dir / "oga.db",
        hf_cache_dir=hf_cache_dir,
        model_host_url=model_host_url,
        model_host_timeout=model_host_timeout,
        model_host_health_timeout=model_host_health_timeout,
        gameart_prompt_model=_first_non_empty(
            source, "GAMEART_PROMPT_MODEL", "MODEL_ALIAS_GAMEART_PROMPT"
        ),
        gameart_vision_model=_first_non_empty(
            source, "GAMEART_VISION_MODEL", "MODEL_ALIAS_GAMEART_VISION"
        ),
        gameart_critique_model=_first_non_empty(
            source, "GAMEART_CRITIQUE_MODEL", "MODEL_ALIAS_GAMEART_CRITIQUE"
        ),
        model_presets_json=_first_non_empty(
            source, "GAMEFOUNDRY_MODEL_ALIASES", "MODEL_PRESETS_JSON"
        ),
    )
