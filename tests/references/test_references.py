from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from src.config import Settings, load_settings
from src.main import create_app
from src.references import (
    get_reference,
    list_collections,
    rebuild_references_index,
    search_references,
)


def _seed_reference_tree(tmp_path: Path) -> Settings:
    ref_dir = tmp_path / "references"

    dt_dir = ref_dir / "dark-tower-1981"
    (dt_dir / "images").mkdir(parents=True, exist_ok=True)
    (dt_dir / "sounds").mkdir(parents=True, exist_ok=True)
    (dt_dir / "NOTES.md").write_text(
        "# Dark Tower (1981)\n\n"
        "## Kingdoms\n"
        "Players cross Arisilon, Brynthia, Durnin and Zenon to collect brass, silver, "
        "and gold keys before storming the Dark Tower.\n\n"
        "## Sounds\n"
        "Includes Orson Welles commercial audio and electronic brigand horn cues.\n",
        encoding="utf-8",
    )
    (dt_dir / "images" / "wos_dragon.jpg").write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
    (dt_dir / "sounds" / "wos_battle.wav").write_bytes(b"RIFF\x00\x00\x00\x00WAVEfmt ")

    rtdt_dir = ref_dir / "return-to-dark-tower"
    (rtdt_dir / "cards" / "foes" / "Frost_Troll").mkdir(parents=True, exist_ok=True)
    (rtdt_dir / "cards" / "foes.csv").write_text(
        "\ufeffName,Tier,Foe type,Notes\n"
        "Frost Troll,2,Beast,Regenerates frozen armor and drains warriors in winter.\n"
        "Shadow Wolves,1,Beast,Packs stalk isolated heroes across dark kingdoms.\n",
        encoding="utf-8",
    )
    (rtdt_dir / "cards" / "foes" / "Frost_Troll" / "Front.png").write_bytes(
        b"\x89PNG\r\n\x1a\nfake-png"
    )

    rl_dir = ref_dir / "ravenloft-i6"
    rl_dir.mkdir(parents=True, exist_ok=True)
    (rl_dir / "ravenloft_image_catalog.md").write_text(
        "# Ravenloft Image Catalog\n\n"
        "## 06 — Gargoyle illustration\n"
        "File `06_ravenloft_gargoyle_illustration.png`: gothic stone gargoyle perched above "
        "Castle Ravenloft battlements.\n",
        encoding="utf-8",
    )
    (rl_dir / "06_ravenloft_gargoyle_illustration.png").write_bytes(b"\x89PNG\r\n\x1a\ngargoyle")

    return load_settings({"DATA_DIR": str(tmp_path)})


def test_index_and_search_markdown_csv_and_companion_media(tmp_path: Path) -> None:
    settings = _seed_reference_tree(tmp_path)
    summary = rebuild_references_index(settings)
    assert summary["ok"] is True
    assert summary["collectionsCount"] == 3
    assert summary["itemsCount"] == 7
    assert summary["chunksCount"] >= 7

    cols = list_collections(settings)
    assert cols["ready"] is True
    col_names = [c["name"] for c in cols["collections"]]
    assert col_names == ["dark-tower-1981", "ravenloft-i6", "return-to-dark-tower"]

    # Markdown section search
    dt_res = search_references(settings, q="Arisilon brass keys")
    assert dt_res["total"] >= 1
    assert dt_res["items"][0]["path"] == "dark-tower-1981/NOTES.md"
    assert "Kingdoms" in dt_res["items"][0]["matchedSection"]

    # CSV entity enrichment lets media search find card image via CSV description
    troll_img = search_references(settings, q="regenerates frozen armor", modality="image")
    assert troll_img["total"] == 1
    assert troll_img["items"][0]["path"] == "return-to-dark-tower/cards/foes/Frost_Troll/Front.png"
    assert troll_img["items"][0]["title"] == "Frost Troll (Front)"

    # Image catalog markdown enriches Ravenloft illustration metadata
    gargoyle_img = search_references(settings, q="gothic stone battlements", modality="image")
    assert gargoyle_img["total"] == 1
    assert gargoyle_img["items"][0]["path"] == "ravenloft-i6/06_ravenloft_gargoyle_illustration.png"

    # Full/windowed read by path
    doc = get_reference(settings, path="dark-tower-1981/NOTES.md", max_chars=200)
    assert doc["title"] == "Dark Tower (1981)"
    assert "Arisilon" in doc["content"]
    assert doc["sections"]

    lookup = TestClient(create_app(settings)).get(
        "/api/references/lookup",
        params={"path": "dark-tower-1981/NOTES.md", "maxChars": 200},
    )
    assert lookup.status_code == 200
    assert lookup.json()["path"] == "dark-tower-1981/NOTES.md"


def test_references_rest_api_and_path_traversal_protection(tmp_path: Path) -> None:
    settings = _seed_reference_tree(tmp_path)
    app = create_app(settings)
    client = TestClient(app)

    # Auto-indexes on first request and reports ready in /health
    cols_resp = client.get("/api/references/collections")
    assert cols_resp.status_code == 200
    assert cols_resp.json()["totalItems"] == 7

    health = client.get("/health").json()
    assert health["references"]["ready"] is True
    assert health["references"]["collectionsCount"] == 3
    assert health["references"]["itemsCount"] == 7

    # Search filtered by collection + modality
    search_resp = client.get(
        "/api/references/search",
        params={"q": "battle", "collection": "dark-tower-1981", "modality": "audio"},
    )
    assert search_resp.status_code == 200
    items = search_resp.json()["items"]
    assert len(items) == 1
    ref_id = items[0]["id"]
    assert items[0]["modality"] == "sfx"

    # Item detail
    detail_resp = client.get(f"/api/references/items/{ref_id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["path"] == "dark-tower-1981/sounds/wos_battle.wav"

    # File streaming
    stream_resp = client.get(items[0]["streamUrl"])
    assert stream_resp.status_code == 200
    assert stream_resp.headers["content-type"].startswith("audio/wav")
    assert stream_resp.content.startswith(b"RIFF")

    # Path traversal rejected
    bad_resp = client.get("/api/references/files/..%2Fsecret.txt")
    assert bad_resp.status_code == 400

    # Explicit reindex endpoint
    reindex_resp = client.post("/api/references/reindex")
    assert reindex_resp.status_code == 200
    assert reindex_resp.json()["itemsCount"] == 7
