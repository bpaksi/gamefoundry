from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from src.config import load_settings
from src.main import create_app
from src.ops import SERVICE_VERSION
from src.references import rebuild_references_index


def _seed_oga(tmp_path: Path) -> None:
    db_path = tmp_path / "oga.db"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE assets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL,
                art_type TEXT NOT NULL DEFAULT '2D Art',
                author TEXT NOT NULL DEFAULT 'Artist',
                description TEXT NOT NULL DEFAULT '',
                tags_json TEXT NOT NULL DEFAULT '[]',
                tags_text TEXT NOT NULL DEFAULT '',
                licenses_json TEXT NOT NULL DEFAULT '["CC0"]',
                files_json TEXT NOT NULL DEFAULT '[]',
                preview_images_json TEXT NOT NULL DEFAULT '[]',
                source_repo TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE asset_licenses (asset_id INTEGER NOT NULL, license TEXT NOT NULL);
            CREATE VIRTUAL TABLE assets_fts USING fts5(
                title, tags_text, description, author,
                content='assets', content_rowid='id'
            );
            INSERT INTO assets (id, url, title, description, tags_json, tags_text)
            VALUES (1, 'https://example.com/tower', 'Obsidian Dark Tower',
                    'Gothic tower with brass keys', '["tower","obsidian"]', 'tower obsidian');
            INSERT INTO asset_licenses (asset_id, license) VALUES (1, 'CC0');
            INSERT INTO assets_fts(assets_fts) VALUES('rebuild');
            """
        )
        conn.commit()
    finally:
        conn.close()


def _seed_refs(tmp_path: Path) -> None:
    notes = tmp_path / "references" / "dark-tower-1981" / "NOTES.md"
    notes.parent.mkdir(parents=True, exist_ok=True)
    notes.write_text(
        "# Dark Tower (1981)\n\n## Keys\nCollect brass, silver, and gold keys.\n",
        encoding="utf-8",
    )


def test_project_art_direction_research_and_critique(tmp_path: Path) -> None:
    _seed_oga(tmp_path)
    _seed_refs(tmp_path)
    settings = load_settings({"DATA_DIR": str(tmp_path)})
    rebuild_references_index(settings)
    client = TestClient(create_app(settings))

    created = client.post(
        "/api/projects",
        json={"name": "Obsidian Keep", "summary": "Retro gothic fortress"},
    )
    assert created.status_code == 201
    project_id = created.json()["id"]

    direction = client.put(
        f"/api/projects/{project_id}/art-direction",
        json={
            "summary": "Obsidian gothic keep with brass accents",
            "palette": ["obsidian", "brass"],
            "characterConsistency": ["hooded wardens with brass keys"],
            "environmentConsistency": ["narrow torchlit stairs"],
            "negativeNotes": ["cartoon outlines"],
        },
    )
    assert direction.status_code == 200
    assert direction.json()["artDirection"]["palette"] == ["obsidian", "brass"]

    collection = client.post(
        f"/api/projects/{project_id}/collections",
        json={"name": "Rule sources", "referenceIds": [1], "assetIds": [1]},
    )
    assert collection.status_code == 201
    assert collection.json()["collections"][0]["name"] == "Rule sources"

    board = client.post(
        f"/api/projects/{project_id}/moodboards",
        json={
            "name": "Tower board",
            "items": [{"kind": "reference", "id": 1, "note": "keys"}],
        },
    )
    assert board.status_code == 201
    assert board.json()["moodboards"][0]["items"][0]["kind"] == "reference"

    research = client.post(
        "/api/research",
        json={"query": "brass keys", "projectId": project_id},
    )
    assert research.status_code == 200
    body = research.json()
    assert body["citations"]
    assert body["explainability"]["modelUsed"] is False
    assert any(c.get("path") == "dark-tower-1981/NOTES.md" for c in body["citations"])

    critique = client.post(
        f"/api/projects/{project_id}/critique",
        json={"subject": "obsidian tower gate", "notes": "keep the brass keys readable"},
    )
    assert critique.status_code == 200
    critique_body = critique.json()
    assert critique_body["modelUsed"] is False
    assert critique_body["critique"]["recommendations"]
    assert critique_body["citations"]


def test_capabilities_diagnostics_and_providers(tmp_path: Path) -> None:
    settings = load_settings({"DATA_DIR": str(tmp_path)})
    client = TestClient(create_app(settings))

    health = client.get("/health").json()
    assert health["ok"] is True
    assert health["status"] in {"ready", "degraded", "unavailable"}
    assert "mediaCache" in health["gameart"] or health["gameart"]["ready"] is False

    caps = client.get("/api/capabilities").json()
    assert caps["version"] == SERVICE_VERSION
    implemented_ids = {item["id"] for item in caps["implemented"]}
    assert "projects" in implemented_ids
    proposed_ids = {item["id"] for item in caps["proposed"]}
    assert "paid-generation" in proposed_ids
    assert "create_project" in caps["mcp"]["tools"]

    diagnostics = client.get("/api/diagnostics").json()
    assert diagnostics["issues"]
    assert diagnostics["recovery"]

    providers = client.get("/api/providers").json()
    ids = {item["id"] for item in providers["providers"]}
    assert "local-gameart" in ids
    assert "external-image" in ids
    paid = next(item for item in providers["providers"] if item["id"] == "external-image")
    assert paid["available"] is False
    assert providers["policy"]["paidCallsRequireApproval"] is True
