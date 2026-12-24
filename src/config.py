from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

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
    # Blank when no model is set, which is the normal state.
    model_host_url: str = ""
    references_dir: Path | None = None
    references_db_path: Path | None = None
    model_host_timeout: float = DEFAULT_MODEL_HOST_TIMEOUT
    model_host_health_timeout: float = DEFAULT_MODEL_HOST_HEALTH_TIMEOUT
    gameart_prompt_model: str | None = None
    gameart_vision_model: str | None = None
    gameart_critique_model: str | None = None
    gameart_research_model: str | None = None
    model_presets_json: str | None = None
    ondemand_cache: bool = False
    # The Rhubarb Lip Sync program. Mouth maps are off without it.
    rhubarb_path: Path | None = None

    def __post_init__(self) -> None:
        if self.references_dir is None:
            object.__setattr__(self, "references_dir", self.data_dir / "references")
        if self.references_db_path is None:
            object.__setattr__(self, "references_db_path", self.data_dir / "references.db")


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    source = os.environ if env is None else env
    data_dir = Path(source.get("DATA_DIR", "/data")).expanduser().resolve()
    hf_cache_raw = source.get("HF_HOME")
    hf_cache_dir = (
        Path(hf_cache_raw).expanduser().resolve()
        if hf_cache_raw
        else (data_dir / "hf_cache")
    )
    model_host_url = source.get("MODEL_HOST_URL", "").strip().rstrip("/")
    model_host_timeout = _parse_positive_float(
        source.get("MODEL_HOST_TIMEOUT"),
        DEFAULT_MODEL_HOST_TIMEOUT,
    )
    model_host_health_timeout = _parse_positive_float(
        source.get("MODEL_HOST_HEALTH_TIMEOUT"),
        DEFAULT_MODEL_HOST_HEALTH_TIMEOUT,
    )
    references_dir_raw = source.get("REFERENCES_DIR")
    references_dir = (
        Path(references_dir_raw).expanduser().resolve()
        if references_dir_raw and references_dir_raw.strip()
        else (data_dir / "references")
    )
    references_db_raw = source.get("REFERENCES_DB_PATH")
    references_db_path = (
        Path(references_db_raw).expanduser().resolve()
        if references_db_raw and references_db_raw.strip()
        else (data_dir / "references.db")
    )
    rhubarb = _first_non_empty(source, "RHUBARB_PATH")
    return Settings(
        data_dir=data_dir,
        db_path=data_dir / "oga.db",
        hf_cache_dir=hf_cache_dir,
        model_host_url=model_host_url,
        references_dir=references_dir,
        references_db_path=references_db_path,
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
        gameart_research_model=_first_non_empty(
            source, "GAMEART_RESEARCH_MODEL", "MODEL_ALIAS_GAMEART_RESEARCH"
        ),
        model_presets_json=_first_non_empty(
            source, "GAMEFOUNDRY_MODEL_ALIASES", "MODEL_PRESETS_JSON"
        ),
        ondemand_cache=(source.get("GAMEFOUNDRY_ONDEMAND_CACHE") or "").strip().lower()
        in {"1", "true", "yes", "on"},
        rhubarb_path=Path(rhubarb).expanduser() if rhubarb else None,
    )
