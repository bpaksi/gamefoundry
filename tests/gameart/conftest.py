from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src.config import Settings, load_settings
from src.main import create_app

SAMPLE_ASSETS: list[dict[str, Any]] = [
    {
        "id": 1,
        "url": "https://opengameart.org/content/dog-like-creature-sprite",
        "title": "Dog-like Creature Sprite",
        "art_type": "2D Art",
        "author": "Alice Artist",
        "description": "Animated quadruped dog-like creature sprite sheet for fantasy worlds.",
        "tags": ["dog", "creature", "fantasy", "sprite"],
        "licenses": ["CC-BY 4.0"],
        "files": [
            {
                "name": "hound_sheet.png",
                "url": "https://opengameart.org/sites/default/files/hound_sheet.png",
                "size": "14.2 Kb",
            },
            {
                "name": "hound_preview.webp",
                "url": "https://opengameart.org/sites/default/files/hound_preview.webp",
                "size": "8.1 Kb",
            },
        ],
        "preview_images": ["https://opengameart.org/sites/default/files/hound_sheet.png"],
        "source_repo": "opengameart",
    },
    {
        "id": 2,
        "url": "https://opengameart.org/content/dog-bark-sfx",
        "title": "Dog Bark and Growl Pack",
        "art_type": "Sound Effect",
        "author": "Bob Foley",
        "description": "Crisp canine bark and low creature growl sound effects.",
        "tags": ["dog", "creature", "sfx", "animal"],
        "licenses": ["CC0"],
        "files": [
            {
                "name": "bark.ogg",
                "url": "https://opengameart.org/sites/default/files/bark.ogg",
                "size": "42.0 Kb",
            },
            {
                "name": "growl.wav",
                "url": "https://opengameart.org/sites/default/files/growl.wav",
                "size": "110.5 Kb",
            },
        ],
        "preview_images": [],
        "source_repo": "opengameart",
    },
    {
        "id": 3,
        "url": "https://opengameart.org/content/creature-den-ambience",
        "title": "Creature Den Theme",
        "art_type": "Music",
        "author": "Clara Composer",
        "description": "Looping moody orchestral track for a wild creature lair.",
        "tags": ["creature", "fantasy", "loop", "ambient"],
        "licenses": ["OGA-BY 3.0", "CC-BY 3.0"],
        "files": [
            {
                "name": "creature_den.mp3",
                "url": "https://opengameart.org/sites/default/files/creature_den.mp3",
                "size": "2.4 Mb",
            }
        ],
        "preview_images": [],
        "source_repo": "opengameart",
    },
    {
        "id": 4,
        "url": "https://opengameart.org/content/stone-floor-texture",
        "title": "Cobblestone Floor Texture",
        "art_type": "Texture",
        "author": "",
        "description": "Seamless stone floor tile texture.",
        "tags": ["stone", "tile", "fantasy"],
        "licenses": ["GPL 3.0"],
        "files": [
            {
                "name": "cobble.png",
                "url": "https://opengameart.org/sites/default/files/cobble.png",
                "size": "64.0 Kb",
            }
        ],
        "preview_images": ["https://opengameart.org/sites/default/files/cobble.png"],
        "source_repo": "opengameart",
    },
    {
        "id": 5,
        "url": "https://opengameart.org/content/starship-laser-sfx",
        "title": "Starship Laser Blast",
        "art_type": "Sound Effect",
        "author": "Dana Synth",
        "description": "Retro sci-fi laser zap effect.",
        "tags": ["scifi", "laser", "sfx"],
        "licenses": ["CC0"],
        "files": [
            {
                "name": "laser.wav",
                "url": "https://opengameart.org/sites/default/files/laser.wav",
                "size": "18.0 Kb",
            }
        ],
        "preview_images": [],
        "source_repo": "opengameart",
    },
    {
        "id": 6,
        "url": "https://opengameart.org/content/wolf-concept-sketch",
        "title": "Wild Hound Concept Sketch",
        "art_type": "Concept Art",
        "author": "Eve Concept",
        "description": "Pencil sketch of a dog-like creature for exploration.",
        "tags": ["dog", "concept", "creature"],
        "licenses": ["CC-BY-SA 4.0"],
        "files": [
            {
                "name": "sketch.jpg",
                "url": "https://opengameart.org/sites/default/files/sketch.jpg",
                "size": "95.0 Kb",
            }
        ],
        "preview_images": ["https://opengameart.org/sites/default/files/sketch.jpg"],
        "source_repo": "opengameart",
    },
]


def seed_full_oga_db(db_path: Path, assets: list[dict[str, Any]] | None = None) -> None:
    rows = SAMPLE_ASSETS if assets is None else assets
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE assets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL,
                art_type TEXT NOT NULL DEFAULT 'Unknown',
                author TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                tags_json TEXT NOT NULL DEFAULT '[]',
                tags_text TEXT NOT NULL DEFAULT '',
                licenses_json TEXT NOT NULL DEFAULT '[]',
                files_json TEXT NOT NULL DEFAULT '[]',
                preview_images_json TEXT NOT NULL DEFAULT '[]',
                source_repo TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE asset_licenses (
                asset_id INTEGER NOT NULL,
                license TEXT NOT NULL,
                FOREIGN KEY (asset_id) REFERENCES assets(id) ON DELETE CASCADE
            );
            CREATE VIRTUAL TABLE assets_fts USING fts5(
                title, tags_text, description, author,
                content='assets', content_rowid='id'
            );
            """
        )

        for asset in rows:
            tags = asset.get("tags", [])
            licenses = asset.get("licenses", [])
            files = asset.get("files", [])
            previews = asset.get("preview_images", [])
            tags_text = ", ".join(tags)

            conn.execute(
                """
                INSERT INTO assets (
                    id, url, title, art_type, author, description,
                    tags_json, tags_text, licenses_json, files_json,
                    preview_images_json, source_repo
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    asset["id"],
                    asset["url"],
                    asset["title"],
                    asset["art_type"],
                    asset.get("author", ""),
                    asset.get("description", ""),
                    json.dumps(tags),
                    tags_text,
                    json.dumps(licenses),
                    json.dumps(files),
                    json.dumps(previews),
                    asset.get("source_repo", "opengameart"),
                ),
            )
            for lic in licenses:
                conn.execute(
                    "INSERT INTO asset_licenses (asset_id, license) VALUES (?, ?)",
                    (asset["id"], lic),
                )

        conn.execute("INSERT INTO assets_fts(assets_fts) VALUES('rebuild')")
        conn.commit()
    finally:
        conn.close()


@pytest.fixture()
def gameart_env(tmp_path: Path) -> tuple[Settings, Path]:
    data_dir = tmp_path / "data"
    hf_cache = data_dir / "hf_cache"
    data_dir.mkdir(parents=True)
    hf_cache.mkdir(parents=True)

    seed_full_oga_db(data_dir / "oga.db")

    # Cache layout 1: hf_cache / "assets" / {id} / {name}
    asset1_dir = hf_cache / "assets" / "1"
    asset1_dir.mkdir(parents=True)
    (asset1_dir / "hound_sheet.png").write_bytes(b"\x89PNG\r\n\x1a\nfakepng")

    # Cache layout 2: hf_cache / {id} / {name}
    asset2_dir = hf_cache / "2"
    asset2_dir.mkdir(parents=True)
    (asset2_dir / "bark.ogg").write_bytes(b"OggSfakeoggbytes")

    # Cache layout 3: hf_cache / {name} (allowed because it belongs to asset 3's files list)
    (hf_cache / "creature_den.mp3").write_bytes(b"ID3fakemp3bytes")

    # Secret file outside hf_cache for traversal / symlink escape tests
    secret_file = tmp_path / "secret.txt"
    secret_file.write_text("TOP_SECRET_DATA", encoding="utf-8")

    settings = load_settings({"DATA_DIR": str(data_dir), "HF_HOME": str(hf_cache)})
    return settings, secret_file


@pytest.fixture()
def api_client(gameart_env: tuple[Settings, Path]) -> TestClient:
    settings, _ = gameart_env
    return TestClient(create_app(settings))
