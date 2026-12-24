from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from src.concept import (
    ConceptStore,
    heuristic_initial_brief,
    heuristic_refine_brief,
)
from src.config import Settings, load_settings
from src.main import create_app
from src.model.client import ModelHostClient

_SCHEMA_SQL = """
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
    title,
    tags_text,
    description,
    author,
    content='assets',
    content_rowid='id'
);
"""


def _seed_concept_fixture(tmp_path: Path) -> Settings:
    db_path = tmp_path / "oga.db"
    hf_cache = tmp_path / "hf_cache"
    hf_cache.mkdir(parents=True, exist_ok=True)

    rows = [
        (
            1,
            "https://opengameart.org/content/dog-creature-sprite",
            "Dog-Like Creature Sprite",
            "2D Art",
            "PixelSmith",
            "Agile hound creature sprite sheet for action RPGs.",
            ["dog", "creature", "hound", "sprite"],
            ["CC-BY 4.0"],
            [
                {
                    "name": "dog_creature.png",
                    "url": "https://opengameart.org/sites/default/files/dog_creature.png",
                    "size": "18 Kb",
                }
            ],
            ["https://opengameart.org/sites/default/files/dog_preview.png"],
        ),
        (
            2,
            "https://opengameart.org/content/dog-growl-sfx",
            "Dog Growl and Bark SFX",
            "Sound Effect",
            "FoleyLab",
            "Deep dog-like creature growls, barks, and heavy breathing.",
            ["dog", "creature", "growl", "sfx"],
            ["CC0"],
            [
                {
                    "name": "dog_growl.ogg",
                    "url": "https://opengameart.org/sites/default/files/dog_growl.ogg",
                    "size": "42 Kb",
                }
            ],
            [],
        ),
        (
            3,
            "https://opengameart.org/content/hound-hunt-theme",
            "Hound Hunt Loop",
            "Music",
            "SynthBard",
            "Tense percussive track for a wild dog creature encounter.",
            ["dog", "creature", "ambient", "music"],
            ["OGA-BY 3.0"],
            [
                {
                    "name": "hound_loop.mp3",
                    "url": "https://opengameart.org/sites/default/files/hound_loop.mp3",
                    "size": "1.2 Mb",
                }
            ],
            [],
        ),
        (
            4,
            "https://opengameart.org/content/armored-wolf-beast",
            "Heavy Armored Wolf Beast",
            "Concept Art",
            "InkForge",
            "Massive wolf-like quadruped wearing a weathered yellow belt and heavy harness.",
            ["wolf", "creature", "heavy", "yellow", "belt"],
            ["CC-BY 3.0"],
            [
                {
                    "name": "wolf_beast.png",
                    "url": "https://opengameart.org/sites/default/files/wolf_beast.png",
                    "size": "210 Kb",
                }
            ],
            ["https://opengameart.org/sites/default/files/wolf_beast_preview.png"],
        ),
        (
            5,
            "https://opengameart.org/content/wolf-howl-pack",
            "Heavy Wolf Howl Pack",
            "Sound Effect",
            "EchoStudio",
            "Low resonant wolf howls and heavy paw footsteps.",
            ["wolf", "howl", "heavy", "sfx"],
            ["CC-BY 4.0"],
            [
                {
                    "name": "wolf_howl.wav",
                    "url": "https://opengameart.org/sites/default/files/wolf_howl.wav",
                    "size": "95 Kb",
                }
            ],
            [],
        ),
    ]

    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(_SCHEMA_SQL)
        for (
            asset_id,
            url,
            title,
            art_type,
            author,
            description,
            tags,
            licenses,
            files,
            previews,
        ) in rows:
            conn.execute(
                """
                INSERT INTO assets (
                    id, url, title, art_type, author, description,
                    tags_json, tags_text, licenses_json, files_json, preview_images_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    asset_id,
                    url,
                    title,
                    art_type,
                    author,
                    description,
                    json.dumps(tags),
                    " ".join(tags),
                    json.dumps(licenses),
                    json.dumps(files),
                    json.dumps(previews),
                ),
            )
            for lic in licenses:
                conn.execute(
                    "INSERT INTO asset_licenses (asset_id, license) VALUES (?, ?)",
                    (asset_id, lic),
                )
        conn.execute("INSERT INTO assets_fts(assets_fts) VALUES('rebuild')")
        conn.commit()
    finally:
        conn.close()

    # Cache two files locally in hf_cache so export_sample reports localPath + cached=True.
    cached_img = hf_cache / "assets" / "4" / "wolf_beast.png"
    cached_img.parent.mkdir(parents=True, exist_ok=True)
    cached_img.write_bytes(b"\x89PNG\r\n\x1a\nfake-png")

    cached_sfx = hf_cache / "assets" / "2" / "dog_growl.ogg"
    cached_sfx.parent.mkdir(parents=True, exist_ok=True)
    cached_sfx.write_bytes(b"OggSfake-ogg")

    return load_settings(
        {
            "DATA_DIR": str(tmp_path),
            "HF_HOME": str(hf_cache),
            "MODEL_HOST_URL": "http://mock-model-host/v1",
        }
    )


def _make_mock_model_client(settings: Settings, handler: Any) -> ModelHostClient:
    return ModelHostClient.from_settings(
        settings,
        transport=httpx.MockTransport(handler),
    )


def test_heuristic_brief_extracts_traits_palette_and_audio() -> None:
    brief, queries = heuristic_initial_brief("dog-like creature")
    assert brief["subject"] == "dog-like creature"
    assert "dog-like creature" in queries

    refined = heuristic_refine_brief(
        brief,
        "bigger, heavier, more wolf-like, yellow belt, deep growl, avoid cartoon",
    )
    assert "yellow" in refined["palette"]
    assert "growl" in refined["audioFeel"]
    assert "avoid cartoon" in refined["negativeNotes"]
    assert any("wolf-like" in t.lower() for t in refined["traits"])


def test_end_to_end_concept_loop_with_mocked_model_host(tmp_path: Path) -> None:
    settings = _seed_concept_fixture(tmp_path)
    calls: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        calls.append(body)
        user_msg = json.loads(body["messages"][-1]["content"])

        if "pinnedReferences" in user_msg:
            content = json.dumps(
                {
                    "imagePrompt": (
                        "Massive heavy wolf-like quadruped creature wearing a weathered "
                        "yellow utility belt, bold silhouette, game-ready concept art"
                    ),
                    "negativePrompt": "blurry, watermark, cartoon, cluttered background",
                    "audioPrompt": "Deep resonant wolf growls and heavy paw impacts",
                    "styleNotes": ["heavy shoulder mass", "high-contrast yellow belt accent"],
                }
            )
        elif user_msg.get("mode") == "initial":
            content = json.dumps(
                {
                    "subject": "dog-like creature",
                    "traits": ["quadruped", "agile hound"],
                    "mood": ["wild"],
                    "palette": ["earth tones"],
                    "audioFeel": ["growl", "bark"],
                    "styleNotes": ["clear silhouette"],
                    "negativeNotes": [],
                    "searchQueries": ["dog creature", "dog growl", "hound"],
                }
            )
        else:
            content = json.dumps(
                {
                    "subject": "heavy wolf-like creature",
                    "traits": ["bigger", "heavier", "wolf-like", "yellow belt"],
                    "mood": ["fierce"],
                    "palette": ["yellow", "charcoal"],
                    "audioFeel": ["deep wolf howl", "heavy footsteps"],
                    "styleNotes": ["bulky silhouette"],
                    "negativeNotes": ["tiny", "cartoon"],
                    "searchQueries": ["wolf heavy belt", "wolf howl", "dog growl"],
                }
            )

        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "model": body["model"],
                "choices": [{"index": 0, "message": {"role": "assistant", "content": content}}],
            },
        )

    model_client = _make_mock_model_client(settings, handler)
    app = create_app(settings, model_client=model_client)
    client = TestClient(app)

    # 1. Start concept session
    start_resp = client.post("/api/concepts", json={"prompt": "dog-like creature"})
    assert start_resp.status_code == 201
    session = start_resp.json()
    session_id = session["id"]
    assert session["modelUsed"] is True
    assert session["brief"]["subject"] == "dog-like creature"
    assert session["candidatesByModality"]["image"] >= 1
    assert session["candidatesByModality"]["sfx"] >= 1
    assert session["candidatesByModality"]["audio"] >= 1

    # 2. Pin an SFX asset (2) and reject an image asset (1)
    ref_resp = client.post(
        f"/api/concepts/{session_id}/references",
        json={"pin": [2], "reject": [1]},
    )
    assert ref_resp.status_code == 200
    ref_body = ref_resp.json()
    assert ref_body["pinnedIds"] == [2]
    assert ref_body["rejectedIds"] == [1]
    assert all(item["id"] != 1 for item in ref_body["candidates"])

    # 3. Refine concept
    refine_resp = client.post(
        f"/api/concepts/{session_id}/refine",
        json={"feedback": "bigger, heavier, more wolf-like, yellow belt"},
    )
    assert refine_resp.status_code == 200
    refined = refine_resp.json()
    assert refined["modelUsed"] is True
    assert len(refined["turns"]) == 2
    assert refined["pinnedIds"] == [2]
    assert refined["rejectedIds"] == [1]
    assert "yellow" in refined["brief"]["palette"]
    assert all(item["id"] != 1 for item in refined["candidates"])
    candidate_ids = [item["id"] for item in refined["candidates"]]
    assert 4 in candidate_ids
    assert 5 in candidate_ids

    # 4. Pin the wolf image asset (4) using single-asset shorthand
    pin_resp = client.post(
        f"/api/concepts/{session_id}/references",
        json={"assetId": 4, "action": "pin"},
    )
    assert pin_resp.status_code == 200
    assert pin_resp.json()["pinnedIds"] == [2, 4]

    # 5. Export Sample handoff package
    sample_resp = client.get(f"/api/concepts/{session_id}/sample")
    assert sample_resp.status_code == 200
    sample = sample_resp.json()
    assert sample["schemaVersion"] == "gamefoundry.sample.v1"
    assert sample["sessionId"] == session_id
    assert sample["modelUsed"] is True
    assert "yellow" in sample["prompts"]["imagePrompt"].lower()
    assert sample["prompts"]["negativePrompt"]
    assert sample["prompts"]["audioPrompt"]

    assert len(sample["references"]) == 2
    assert len(sample["referencesByModality"]["images"]) == 1
    assert len(sample["referencesByModality"]["sfx"]) == 1

    wolf_ref = sample["referencesByModality"]["images"][0]
    assert wolf_ref["id"] == 4
    assert wolf_ref["files"][0]["cached"] is True
    assert wolf_ref["files"][0]["localPath"].endswith("wolf_beast.png")
    assert wolf_ref["files"][0]["streamUrl"] == "/api/art/assets/4/files/wolf_beast.png"

    # Attribution credits include CC-BY 3.0 required credit for asset 4 and CC0 for asset 2
    assert len(sample["attributions"]) == 2
    assert "Heavy Armored Wolf Beast" in sample["creditsText"]
    assert "InkForge" in sample["creditsText"]
    assert "Dog Growl and Bark SFX" in sample["allCreditsText"]

    # Verify session persists and appears in list/get endpoints
    list_resp = client.get("/api/concepts")
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 1
    assert list_resp.json()["items"][0]["id"] == session_id

    get_resp = client.get(f"/api/concepts/{session_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["pinnedIds"] == [2, 4]
    assert len(calls) == 3


def test_offline_model_host_falls_back_to_keyword_search_and_export(tmp_path: Path) -> None:
    settings = _seed_concept_fixture(tmp_path)

    def offline_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    model_client = _make_mock_model_client(settings, offline_handler)
    client = TestClient(create_app(settings, model_client=model_client))

    # Create works offline
    start_resp = client.post("/api/concepts", json={"prompt": "dog-like creature"})
    assert start_resp.status_code == 201
    session = start_resp.json()
    session_id = session["id"]
    assert session["modelUsed"] is False
    assert session["fallbackReason"]
    assert len(session["candidates"]) >= 2

    # Pin asset 4, reject asset 1
    assert (
        client.post(
            f"/api/concepts/{session_id}/references",
            json={"pin": [4], "reject": [1]},
        ).status_code
        == 200
    )

    # Refine works offline via keyword fallback
    refine_resp = client.post(
        f"/api/concepts/{session_id}/refine",
        json={"feedback": "bigger, heavier, wolf-like, yellow belt"},
    )
    assert refine_resp.status_code == 200
    refined = refine_resp.json()
    assert refined["modelUsed"] is False
    assert refined["fallbackReason"]
    assert "yellow" in refined["brief"]["palette"]
    assert refined["pinnedIds"] == [4]
    assert all(item["id"] != 1 for item in refined["candidates"])
    assert any(item["id"] == 4 for item in refined["candidates"])

    # Export Sample works offline via deterministic prompt synthesis
    sample_resp = client.get(f"/api/concepts/{session_id}/sample")
    assert sample_resp.status_code == 200
    sample = sample_resp.json()
    assert sample["modelUsed"] is False
    assert sample["fallbackReason"]
    assert "dog-like creature" in sample["prompts"]["imagePrompt"].lower()
    assert "yellow" in sample["prompts"]["imagePrompt"].lower()
    assert len(sample["references"]) == 1
    assert sample["references"][0]["id"] == 4


def test_a_concept_works_with_no_model_set(tmp_path: Path) -> None:
    _seed_concept_fixture(tmp_path)
    client = TestClient(create_app(load_settings({"DATA_DIR": str(tmp_path)})))

    made = client.post("/api/concepts", json={"prompt": "A dog-like creature that growls"})
    assert made.status_code == 201
    session = made.json()
    assert session["modelUsed"] is False
    assert session["fallbackReason"] == "No model is set"
    assert session["candidates"]
    sample = client.get(f"/api/concepts/{session['id']}/sample")
    assert sample.status_code == 200


def test_non_json_model_output_falls_back_gracefully(tmp_path: Path) -> None:
    settings = _seed_concept_fixture(tmp_path)

    def prose_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-prose",
                "object": "chat.completion",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": "Sure! Here are some ideas about wolves.",
                        },
                    }
                ],
            },
        )

    model_client = _make_mock_model_client(settings, prose_handler)
    client = TestClient(create_app(settings, model_client=model_client))

    resp = client.post("/api/concepts", json={"prompt": "wolf creature"})
    assert resp.status_code == 201
    body = resp.json()
    assert body["modelUsed"] is False
    assert "non-JSON" in (body["fallbackReason"] or "")
    assert len(body["candidates"]) >= 1


def test_concept_error_handling_and_validation(tmp_path: Path) -> None:
    settings = _seed_concept_fixture(tmp_path)

    def offline_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=request)

    client = TestClient(
        create_app(settings, model_client=_make_mock_model_client(settings, offline_handler))
    )

    # Missing session -> 404
    assert client.get("/api/concepts/nonexistent-id").status_code == 404
    assert (
        client.post(
            "/api/concepts/nonexistent-id/refine",
            json={"feedback": "more fierce"},
        ).status_code
        == 404
    )
    assert client.get("/api/concepts/nonexistent-id/sample").status_code == 404

    # Invalid session id with traversal chars -> 400
    assert client.get("/api/concepts/bad$id").status_code == 400

    # Create valid session, then test pinning nonexistent asset -> 404
    session_id = client.post("/api/concepts", json={"prompt": "wolf"}).json()["id"]
    assert (
        client.post(
            f"/api/concepts/{session_id}/references",
            json={"pin": [9999]},
        ).status_code
        == 404
    )

    # Empty references update -> 400
    assert client.post(f"/api/concepts/{session_id}/references", json={}).status_code == 400

    # Partial single-asset update -> 400
    assert (
        client.post(
            f"/api/concepts/{session_id}/references",
            json={"assetId": 1},
        ).status_code
        == 400
    )

    # Unpin and unreject work cleanly
    assert (
        client.post(
            f"/api/concepts/{session_id}/references",
            json={"pin": [1], "reject": [2]},
        ).status_code
        == 200
    )
    un_resp = client.post(
        f"/api/concepts/{session_id}/references",
        json={"unpin": [1], "unreject": [2]},
    )
    assert un_resp.status_code == 200
    assert un_resp.json()["pinnedIds"] == []
    assert un_resp.json()["rejectedIds"] == []

    # Missing oga.db -> 503
    missing_db_settings = load_settings({"DATA_DIR": str(tmp_path / "empty_dir")})
    missing_client = TestClient(
        create_app(
            missing_db_settings,
            model_client=_make_mock_model_client(missing_db_settings, offline_handler),
        )
    )
    assert missing_client.post("/api/concepts", json={"prompt": "wolf"}).status_code == 503


def test_concept_store_rejects_path_traversal(tmp_path: Path) -> None:
    store = ConceptStore(tmp_path / "concepts")
    with pytest.raises(Exception, match="Invalid concept session id"):
        store.load("../escape")
