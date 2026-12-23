from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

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


def _seed_mcp_fixture(tmp_path: Path) -> Settings:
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
            "Agile hound creature sprite sheet.",
            ["dog", "creature", "hound"],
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
            "Dog Growl SFX",
            "Sound Effect",
            "FoleyLab",
            "Deep dog-like creature growls and barks.",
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
            "Percussive loop for a wild dog creature chase.",
            ["dog", "creature", "music"],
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
            "Massive wolf-like quadruped wearing a yellow belt.",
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

    cached_img = hf_cache / "assets" / "4" / "wolf_beast.png"
    cached_img.parent.mkdir(parents=True, exist_ok=True)
    cached_img.write_bytes(b"\x89PNG\r\n\x1a\nfake-png")

    return load_settings(
        {
            "DATA_DIR": str(tmp_path),
            "HF_HOME": str(hf_cache),
            "MODEL_HOST_URL": "http://mock-model-host/v1",
        }
    )


class _SimpleMCPClient:
    """Minimal Streamable HTTP MCP JSON-RPC client for end-to-end verification."""

    def __init__(self, http_client: TestClient) -> None:
        self._http = http_client
        self._next_id = 1
        self.session_id: str | None = None

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {"Accept": "application/json, text/event-stream"}
        if self.session_id:
            headers["MCP-Session-Id"] = self.session_id
        if extra:
            headers.update(extra)
        return headers

    def rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        req_id = self._next_id
        self._next_id += 1
        body: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            body["params"] = params
        resp = self._http.post("/mcp", json=body, headers=self._headers())
        assert resp.status_code == 200
        if "mcp-session-id" in resp.headers:
            self.session_id = resp.headers["mcp-session-id"]
        data = resp.json()
        assert data["jsonrpc"] == "2.0"
        assert data["id"] == req_id
        return data

    def notify(self, method: str, params: dict[str, Any] | None = None) -> int:
        body: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            body["params"] = params
        resp = self._http.post("/mcp", json=body, headers=self._headers())
        return resp.status_code

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        res = self.rpc("tools/call", {"name": name, "arguments": arguments or {}})
        assert "result" in res, f"Unexpected JSON-RPC error: {res}"
        return res["result"]


def _make_mock_model_client(settings: Settings) -> ModelHostClient:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        user_msg = json.loads(body["messages"][-1]["content"])
        if "pinnedReferences" in user_msg:
            content = json.dumps(
                {
                    "imagePrompt": (
                        "Heavy wolf-like creature with weathered yellow belt, game concept art"
                    ),
                    "negativePrompt": "blurry, watermark, text",
                    "audioPrompt": "Deep canine growls and heavy paw impacts",
                    "styleNotes": ["strong silhouette", "yellow belt focal accent"],
                }
            )
        elif user_msg.get("mode") == "initial":
            content = json.dumps(
                {
                    "subject": "dog-like creature",
                    "traits": ["agile", "hound"],
                    "mood": ["wild"],
                    "palette": ["brown"],
                    "audioFeel": ["growl"],
                    "styleNotes": ["clear silhouette"],
                    "negativeNotes": [],
                    "searchQueries": ["dog creature", "dog growl"],
                }
            )
        else:
            content = json.dumps(
                {
                    "subject": "heavy wolf-like creature",
                    "traits": ["bigger", "heavier", "wolf-like", "yellow belt"],
                    "mood": ["fierce"],
                    "palette": ["yellow", "charcoal"],
                    "audioFeel": ["deep growl"],
                    "styleNotes": ["bulky silhouette"],
                    "negativeNotes": ["cartoon"],
                    "searchQueries": ["wolf yellow belt", "dog growl"],
                }
            )

        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-mcp",
                "object": "chat.completion",
                "model": body["model"],
                "choices": [{"index": 0, "message": {"role": "assistant", "content": content}}],
            },
        )

    return ModelHostClient.from_settings(settings, transport=httpx.MockTransport(handler))


def test_mcp_lists_all_7_tools_and_runs_full_concept_workflow(tmp_path: Path) -> None:
    settings = _seed_mcp_fixture(tmp_path)
    app = create_app(settings, model_client=_make_mock_model_client(settings))
    http_client = TestClient(app)
    mcp = _SimpleMCPClient(http_client)

    # 1. Initialize + initialized notification + ping
    init = mcp.rpc(
        "initialize",
        {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest-mcp-client", "version": "1.0.0"},
        },
    )
    assert init["result"]["protocolVersion"] == "2025-03-26"
    assert init["result"]["serverInfo"]["name"] == "gamefoundry"
    assert mcp.session_id is not None
    assert mcp.notify("notifications/initialized") == 202
    assert mcp.rpc("ping")["result"] == {}

    # 2. tools/list returns typed tools, including additive project tools
    tools_resp = mcp.rpc("tools/list")
    tools = tools_resp["result"]["tools"]
    tool_names = [t["name"] for t in tools]
    assert tool_names == [
        "search_art",
        "get_asset",
        "list_facets",
        "start_concept",
        "refine_concept",
        "pin_reference",
        "export_sample",
        "list_reference_collections",
        "search_references",
        "get_reference",
        "list_projects",
        "create_project",
        "get_project",
        "update_art_direction",
        "research",
        "critique_project",
    ]
    for tool in tools:
        assert tool["description"]
        assert tool["inputSchema"]["type"] == "object"

    # 3. list_facets + search_art + get_asset
    facets = mcp.call_tool("list_facets")
    assert facets["isError"] is False
    assert facets["structuredContent"]["types"]

    search = mcp.call_tool("search_art", {"q": "dog-like creature"})
    assert search["isError"] is False
    search_data = search["structuredContent"]
    assert search_data["byModality"]["image"] >= 1
    assert search_data["byModality"]["sfx"] >= 1
    assert search_data["byModality"]["audio"] >= 1

    asset = mcp.call_tool("get_asset", {"asset_id": 4})
    assert asset["isError"] is False
    assert asset["structuredContent"]["title"] == "Heavy Armored Wolf Beast"
    assert "InkForge" in asset["structuredContent"]["attribution"]["creditLine"]

    # 4. Full iterative concept loop: start -> pin/reject -> refine -> pin -> export_sample
    started = mcp.call_tool("start_concept", {"prompt": "dog-like creature"})
    assert started["isError"] is False
    session_id = started["structuredContent"]["id"]

    pinned_sfx = mcp.call_tool(
        "pin_reference",
        {"session_id": session_id, "asset_id": 2, "action": "pin", "reject": [1]},
    )
    assert pinned_sfx["isError"] is False
    assert pinned_sfx["structuredContent"]["pinnedIds"] == [2]
    assert pinned_sfx["structuredContent"]["rejectedIds"] == [1]

    refined = mcp.call_tool(
        "refine_concept",
        {
            "session_id": session_id,
            "feedback": "bigger, heavier, more wolf-like, yellow belt",
        },
    )
    assert refined["isError"] is False
    refined_data = refined["structuredContent"]
    assert refined_data["pinnedIds"] == [2]
    assert all(item["id"] != 1 for item in refined_data["candidates"])
    assert any(item["id"] == 4 for item in refined_data["candidates"])

    pinned_img = mcp.call_tool(
        "pin_reference",
        {"session_id": session_id, "asset_id": 4},
    )
    assert pinned_img["isError"] is False
    assert pinned_img["structuredContent"]["pinnedIds"] == [2, 4]

    exported = mcp.call_tool("export_sample", {"session_id": session_id})
    assert exported["isError"] is False
    sample = exported["structuredContent"]
    assert sample["schemaVersion"] == "gamefoundry.sample.v1"
    assert "yellow" in sample["prompts"]["imagePrompt"].lower()
    assert len(sample["references"]) == 2
    wolf_ref = sample["referencesByModality"]["images"][0]
    assert wolf_ref["files"][0]["cached"] is True
    assert wolf_ref["files"][0]["localPath"].endswith("wolf_beast.png")
    assert "Heavy Armored Wolf Beast" in sample["creditsText"]

    # Verify text content matches structuredContent JSON
    assert json.loads(exported["content"][0]["text"]) == sample


def test_mcp_transport_sse_batch_and_error_handling(tmp_path: Path) -> None:
    settings = _seed_mcp_fixture(tmp_path)
    app = create_app(settings, model_client=_make_mock_model_client(settings))
    client = TestClient(app)

    # SSE framing when client accepts only text/event-stream
    sse_resp = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        headers={"Accept": "text/event-stream"},
    )
    assert sse_resp.status_code == 200
    assert sse_resp.headers["content-type"].startswith("text/event-stream")
    assert "event: message\ndata: " in sse_resp.text

    # Batch JSON-RPC request
    batch_resp = client.post(
        "/mcp",
        json=[
            {"jsonrpc": "2.0", "id": 10, "method": "ping"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 11, "method": "tools/list"},
        ],
    )
    assert batch_resp.status_code == 200
    batch_data = batch_resp.json()
    assert len(batch_data) == 2
    assert batch_data[0]["id"] == 10
    assert batch_data[1]["id"] == 11

    # Unknown tool -> JSON-RPC -32602
    unknown_tool = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 20,
            "method": "tools/call",
            "params": {"name": "no_such_tool", "arguments": {}},
        },
    )
    assert unknown_tool.status_code == 200
    assert unknown_tool.json()["error"]["code"] == -32602

    # Unknown method -> JSON-RPC -32601
    unknown_method = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 21, "method": "resources/list"},
    )
    assert unknown_method.status_code == 200
    assert unknown_method.json()["error"]["code"] == -32601

    # Tool domain error (missing asset) -> structured isError=True
    missing_asset = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 22,
            "method": "tools/call",
            "params": {"name": "get_asset", "arguments": {"asset_id": 9999}},
        },
    )
    assert missing_asset.status_code == 200
    assert missing_asset.json()["result"]["isError"] is True
    assert missing_asset.json()["result"]["structuredContent"]["error"] == "AssetNotFoundError"

    # Tool argument validation error -> structured isError=True
    bad_args = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 23,
            "method": "tools/call",
            "params": {"name": "start_concept", "arguments": {}},
        },
    )
    assert bad_args.status_code == 200
    assert bad_args.json()["result"]["isError"] is True
    assert bad_args.json()["result"]["structuredContent"]["error"] == "validation_error"

    # Parse error -> 400 with JSON-RPC -32700
    bad_json = client.post(
        "/mcp",
        content=b"{not-valid-json",
        headers={"Content-Type": "application/json"},
    )
    assert bad_json.status_code == 400
    assert bad_json.json()["error"]["code"] == -32700

    # DELETE /mcp -> 204, GET /mcp -> 405
    assert client.delete("/mcp").status_code == 204
    get_resp = client.get("/mcp")
    assert get_resp.status_code == 405
    assert "POST" in get_resp.headers["allow"]


def test_mcp_reference_library_tools(tmp_path: Path) -> None:
    settings = _seed_mcp_fixture(tmp_path)
    ref_doc = tmp_path / "references" / "dark-tower-1981" / "NOTES.md"
    ref_doc.parent.mkdir(parents=True, exist_ok=True)
    ref_doc.write_text(
        "# Dark Tower (1981)\n\n## Kingdoms\nArisilon, Brynthia, Durnin, Zenon.\n",
        encoding="utf-8",
    )

    app = create_app(settings, model_client=_make_mock_model_client(settings))
    mcp = _SimpleMCPClient(TestClient(app))

    cols = mcp.call_tool("list_reference_collections")
    assert cols["isError"] is False
    assert cols["structuredContent"]["collections"][0]["name"] == "dark-tower-1981"

    found = mcp.call_tool("search_references", {"q": "Arisilon"})
    assert found["isError"] is False
    assert found["structuredContent"]["total"] == 1
    ref_id = found["structuredContent"]["items"][0]["id"]

    fetched = mcp.call_tool("get_reference", {"ref_id": ref_id})
    assert fetched["isError"] is False
    assert "Brynthia" in fetched["structuredContent"]["content"]

    missing = mcp.call_tool("get_reference", {"ref_id": 99999})
    assert missing["isError"] is True
    assert missing["structuredContent"]["error"] == "ReferenceNotFoundError"
