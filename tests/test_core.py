from __future__ import annotations

from pathlib import Path

import pytest

from app.db import get_asset, get_stats, replace_catalog, search_assets
from app.indexer import normalize_record
from app.projects import (
    build_prompt_pack,
    list_projects,
    load_project_context,
    save_project_context,
)


def test_normalize_and_search(tmp_path: Path) -> None:
    db_path = tmp_path / "oga.db"
    raw_records = [
        {
            "url": "https://opengameart.org/content/iron-door",
            "title": "Heavy Iron Dungeon Door",
            "art_type": "Sound Effect",
            "author": "foley_artist",
            "description": "Creaking iron gate and heavy stone slam.",
            "tags": ["door", "creak", "dungeon"],
            "licenses": ["CC0"],
            "files": ["door_open.wav", "door_slam.wav"],
        },
        {
            "url": "https://opengameart.org/content/castle-tiles",
            "title": "Gothic Castle Tileset",
            "art_type": "2D Art",
            "author": "pixel_mage",
            "description": "Top-down candlelit dungeon stone bricks.",
            "tags": "tileset, gothic, stone",
            "licenses": ["CC-BY 3.0", "OGA-BY 3.0"],
            "files": ["castle.png"],
        },
    ]

    normalized = [normalize_record(r, "nyuuzyou/OpenGameArt-Mixed-Licenses") for r in raw_records]
    records = [r for r in normalized if r is not None]

    stats = replace_catalog(records, repos=["nyuuzyou/OpenGameArt-Mixed-Licenses"], db_path=db_path)
    assert stats["total_assets"] == 2

    res = search_assets(q="dungeon", db_path=db_path)
    assert res["total"] == 2

    sfx = search_assets(q="door", art_type="Sound Effect", license_name="CC0", db_path=db_path)
    assert sfx["total"] == 1
    assert sfx["items"][0]["title"] == "Heavy Iron Dungeon Door"

    asset = get_asset(sfx["items"][0]["id"], db_path=db_path)
    assert asset is not None
    assert asset["files"] == ["door_open.wav", "door_slam.wav"]

    final_stats = get_stats(db_path)
    assert len(final_stats["art_types"]) == 2
    assert any(l["name"] == "CC0" for l in final_stats["licenses"])


def test_project_context_and_prompt_pack(tmp_path: Path) -> None:
    game_dir = tmp_path / "bloodtower"
    game_dir.mkdir()
    (game_dir / ".git").mkdir()

    projects = list_projects(tmp_path)
    assert len(projects) == 1
    assert projects[0]["name"] == "bloodtower"
    assert projects[0]["has_context"] is False
    assert projects[0]["is_git_repo"] is True

    saved = save_project_context(
        "bloodtower",
        {
            "genre": "Dark Fantasy",
            "art_style": "oil painting, candlelit",
            "audio_vibe": "gritty realistic Foley",
        },
        projects_dir=tmp_path,
    )
    assert (game_dir / ".gamefoundry" / "project.yaml").is_file()
    assert saved["art_style"] == "oil painting, candlelit"

    loaded = load_project_context("bloodtower", projects_dir=tmp_path)
    assert loaded["genre"] == "Dark Fantasy"

    with pytest.raises(ValueError):
        load_project_context("../etc", projects_dir=tmp_path)

    pack = build_prompt_pack(
        asset_kind="image",
        idea="Burgomaster stair at dawn",
        context=loaded,
        references=[
            {
                "title": "Gothic Castle Tileset",
                "art_type": "2D Art",
                "url": "https://opengameart.org/content/castle-tiles",
                "author": "pixel_mage",
                "licenses": ["CC-BY 3.0"],
            }
        ],
    )
    assert "oil painting, candlelit" in pack["prompt"]
    assert pack["asset_job_snippet"]["id"] == "picture.burgomaster-stair-at-dawn"
    assert "Gothic Castle Tileset" in pack["markdown"]
