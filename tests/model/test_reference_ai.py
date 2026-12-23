from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

from src.config import load_settings
from src.main import create_app
from src.model.client import ModelHostClient
from src.references import rebuild_references_index


def _seed_refs(tmp_path: Path) -> None:
    dt = tmp_path / "references" / "dark-tower-1981"
    dt.mkdir(parents=True, exist_ok=True)
    (dt / "NOTES.md").write_text(
        "# Dark Tower (1981)\n\n"
        "## Siege\n"
        "To storm the Dark Tower you need the brass, silver, and gold keys. "
        "The tower is guarded by 17 to 64 brigands.\n",
        encoding="utf-8",
    )
    rtdt = tmp_path / "references" / "return-to-dark-tower"
    (rtdt / "cards").mkdir(parents=True, exist_ok=True)
    (rtdt / "cards" / "adversaries.csv").write_text(
        "Name,Level,Combat type,Event\n"
        "Gravemaw,5,Melee,Gravemaw mutates foes and adds battle cards.\n",
        encoding="utf-8",
    )


def _seed_minimal_oga(tmp_path: Path) -> None:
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
            VALUES (1, 'https://example.com/tower', 'Dark Tower Silhouette',
                    'Gothic obsidian tower', '["tower","dark"]', 'tower dark');
            INSERT INTO asset_licenses (asset_id, license) VALUES (1, 'CC0');
            INSERT INTO assets_fts(assets_fts) VALUES('rebuild');
            """
        )
        conn.commit()
    finally:
        conn.close()


def test_gameart_research_preset_auto_injects_local_references(tmp_path: Path) -> None:
    _seed_refs(tmp_path)
    settings = load_settings(
        {"DATA_DIR": str(tmp_path), "MODEL_HOST_URL": "http://mock-model-host/v1"}
    )
    rebuild_references_index(settings)

    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured["body"] = body
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-ref-1",
                "object": "chat.completion",
                "model": body["model"],
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": "You need the brass, silver, and gold keys.",
                        },
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    client = TestClient(
        create_app(
            settings,
            model_client=ModelHostClient.from_settings(
                settings,
                transport=httpx.MockTransport(handler),
            ),
        )
    )

    resp = client.post(
        "/v1/chat/completions",
        json={
            "model": "gameart-research",
            "messages": [{"role": "user", "content": "What keys are needed for the Dark Tower?"}],
            "reference_collection": "dark-tower-1981",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "gamefoundry_references" in data
    assert data["gamefoundry_references"]["injected"][0]["path"] == "dark-tower-1981/NOTES.md"

    # Extension fields must not leak upstream; injected context must reach the local model
    sent = captured["body"]
    assert "use_references" not in sent
    assert "reference_collection" not in sent
    system_blob = "\n".join(
        m["content"] for m in sent["messages"] if m["role"] == "system"
    )
    assert "dark-tower-1981/NOTES.md" in system_blob
    assert "brass, silver, and gold keys" in system_blob


def test_local_ai_autonomous_reference_tool_calling_loop(tmp_path: Path) -> None:
    _seed_refs(tmp_path)
    settings = load_settings(
        {"DATA_DIR": str(tmp_path), "MODEL_HOST_URL": "http://mock-model-host/v1"}
    )
    rebuild_references_index(settings)

    calls: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        calls.append(body)
        if len(calls) == 1:
            # Round 1: local model decides to search local references
            tool_names = [t["function"]["name"] for t in body.get("tools") or []]
            assert "search_references" in tool_names
            assert "get_reference" in tool_names
            return httpx.Response(
                200,
                json={
                    "id": "chatcmpl-tool-1",
                    "object": "chat.completion",
                    "model": body["model"],
                    "choices": [
                        {
                            "index": 0,
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "search_references",
                                            "arguments": json.dumps({"q": "Gravemaw"}),
                                        },
                                    }
                                ],
                            },
                            "finish_reason": "tool_calls",
                        }
                    ],
                },
            )

        # Round 2: verify tool output was fed back and return final grounded answer
        tool_msgs = [m for m in body["messages"] if m.get("role") == "tool"]
        assert len(tool_msgs) == 1
        tool_result = json.loads(tool_msgs[0]["content"])
        assert tool_result["total"] == 1
        assert tool_result["items"][0]["path"] == "return-to-dark-tower/cards/adversaries.csv"

        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-tool-2",
                "object": "chat.completion",
                "model": body["model"],
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": "Gravemaw is a Level 5 Melee adversary that mutates foes.",
                        },
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    client = TestClient(
        create_app(
            settings,
            model_client=ModelHostClient.from_settings(
                settings,
                transport=httpx.MockTransport(handler),
            ),
        )
    )

    resp = client.post(
        "/v1/chat/completions",
        json={
            "model": "llama3.2",
            "messages": [{"role": "user", "content": "Tell me about Gravemaw."}],
            "enable_reference_tools": True,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert len(calls) == 2
    assert "Level 5 Melee" in body["choices"][0]["message"]["content"]
    assert body["gamefoundry_references"]["toolCalls"] == [
        {"tool": "search_references", "arguments": '{"q": "Gravemaw"}', "ok": True}
    ]


def test_concept_session_grounds_local_ai_with_references(tmp_path: Path) -> None:
    _seed_refs(tmp_path)
    _seed_minimal_oga(tmp_path)
    settings = load_settings(
        {"DATA_DIR": str(tmp_path), "MODEL_HOST_URL": "http://mock-model-host/v1"}
    )
    rebuild_references_index(settings)

    seen_payloads: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        user_payload = json.loads(body["messages"][-1]["content"])
        seen_payloads.append(user_payload)
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-concept-ref",
                "object": "chat.completion",
                "model": body["model"],
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(
                                {
                                    "subject": "obsidian dark tower",
                                    "traits": ["brigand siege", "brass silver gold keys"],
                                    "mood": ["ominous"],
                                    "palette": ["obsidian", "gold"],
                                    "audioFeel": ["electronic horn"],
                                    "styleNotes": ["retro gothic"],
                                    "negativeNotes": [],
                                    "searchQueries": ["dark tower"],
                                }
                            ),
                        },
                    }
                ],
            },
        )

    client = TestClient(
        create_app(
            settings,
            model_client=ModelHostClient.from_settings(
                settings,
                transport=httpx.MockTransport(handler),
            ),
        )
    )

    resp = client.post("/api/concepts", json={"prompt": "Dark Tower siege with brass keys"})
    assert resp.status_code == 201
    session = resp.json()
    assert len(seen_payloads) == 1
    assert "localReferenceContext" in seen_payloads[0]
    assert "dark-tower-1981/NOTES.md" in seen_payloads[0]["localReferenceContext"]
    assert session["referenceMatches"]
    assert session["referenceMatches"][0]["path"] == "dark-tower-1981/NOTES.md"
