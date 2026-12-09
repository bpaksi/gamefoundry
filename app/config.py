from __future__ import annotations

import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data")).resolve()
PROJECTS_DIR = Path(os.environ.get("PROJECTS_DIR", "/projects")).resolve()
DB_PATH = DATA_DIR / "oga.db"

DEFAULT_OGA_REPOS = [
    "nyuuzyou/OpenGameArt-CC-BY-3.0",
    "nyuuzyou/OpenGameArt-Mixed-Licenses",
    "nyuuzyou/OpenGameArt-OGA-BY-4.0",
]
