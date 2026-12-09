from __future__ import annotations

from pathlib import Path

import pytest

from app.db import get_asset, get_stats, replace_catalog, search_assets
from app.indexer import normalize_record
from app.projects import (
    build_prompt_pack,
    delete_pack_asset,
    list_pack_assets,
    list_packs,
    list_projects,
    load_project_context,
    save_project_context,
    upsert_pack_asset,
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


def test_multi_pack_and_single_pack_tracking(tmp_path: Path) -> None:
    # Multi-pack project (DarkTower style)
    dt = tmp_path / "DarkTower"
    base_pack = dt / "packs" / "base"
    (base_pack / "assets").mkdir(parents=True)
    (base_pack / "assets" / "snd.battle_start.m4a").write_bytes(b"audio")
    (base_pack / "pack.yaml").write_text(
        """
pack_id: base
title: Base Pack
assets:
  - {id: snd.battle_start, type: sfx, target: storyboard, status: final, path: assets/snd.battle_start.m4a}
  - {id: portrait.hero-a, type: portrait, target: ipad, status: missing, path: assets/portrait.hero-a.webp}
""",
        encoding="utf-8",
    )

    dracula_pack = dt / "packs" / "dracula"
    (dracula_pack / "assets").mkdir(parents=True)
    (dracula_pack / "pack.yaml").write_text(
        "pack_id: dracula\ntitle: The Count of Vellmoor\ncover: assets/cover.png\n",
        encoding="utf-8",
    )
    (dracula_pack / "cast.yaml").write_text(
        "- id: count\n  name: The Count\n  voice: {provider: gemini-tts, name: Algieba, style: menacing}\n  portrait: por.count\n",
        encoding="utf-8",
    )

    # Single-pack project (Gilt-Frame style)
    gf = tmp_path / "Gilt-Frame"
    gf.mkdir()

    projects = {p["name"]: p for p in list_projects(tmp_path)}
    assert projects["DarkTower"]["has_packs"] is True
    assert projects["DarkTower"]["pack_count"] == 2
    assert projects["Gilt-Frame"]["has_packs"] is False
    assert projects["Gilt-Frame"]["pack_count"] == 1

    dt_packs = list_packs("DarkTower", tmp_path)
    assert [p["id"] for p in dt_packs] == ["base", "dracula"]

    base_assets = list_pack_assets("DarkTower", "base", tmp_path)
    assert base_assets["summary"]["total"] == 2
    assert base_assets["summary"]["exists_on_disk"] == 1
    assert base_assets["summary"]["missing"] == 1

    dracula_assets = list_pack_assets("DarkTower", "dracula", tmp_path)
    ids = {a["id"] for a in dracula_assets["items"]}
    assert {"cover", "por.count", "voice.count"}.issubset(ids)

    # Single-pack tracking via .gamefoundry/assets/default.yaml
    gf_packs = list_packs("Gilt-Frame", tmp_path)
    assert len(gf_packs) == 1 and gf_packs[0]["is_single_pack"] is True

    updated = upsert_pack_asset(
        "Gilt-Frame",
        "default",
        {"id": "sfx.chime", "title": "Gallery Chime", "kind": "sfx", "path": "assets/chime.wav", "status": "missing"},
        tmp_path,
    )
    assert updated["summary"]["total"] == 1
    assert updated["items"][0]["file_exists"] is False

    # Create file on disk and verify live existence tracking
    (gf / "assets").mkdir()
    (gf / "assets" / "chime.wav").write_bytes(b"RIFF")
    refreshed = list_pack_assets("Gilt-Frame", "default", tmp_path)
    assert refreshed["items"][0]["file_exists"] is True

    after_delete = delete_pack_asset("Gilt-Frame", "default", "sfx.chime", tmp_path)
    assert after_delete["summary"]["total"] == 0


def test_project_context_and_prompt_pack(tmp_path: Path) -> None:
    game_dir = tmp_path / "bloodtower"
    game_dir.mkdir()
    (game_dir / ".git").mkdir()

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
        asset_id="painting.n1-house",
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
    assert pack["asset_job_snippet"]["id"] == "painting.n1-house"
    assert "Gothic Castle Tileset" in pack["markdown"]
