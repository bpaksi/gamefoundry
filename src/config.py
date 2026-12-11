from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MODEL_HOST_URL = "http://localhost:11434/v1"


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    db_path: Path
    hf_cache_dir: Path
    model_host_url: str


def load_settings(env: dict[str, str] | None = None) -> Settings:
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
    return Settings(
        data_dir=data_dir,
        db_path=data_dir / "oga.db",
        hf_cache_dir=hf_cache_dir,
        model_host_url=model_host_url,
    )
