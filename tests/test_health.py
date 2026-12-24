from __future__ import annotations

import sqlite3
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from src.config import DEFAULT_MODEL_HOST_TIMEOUT, load_settings
from src.main import create_app
from src.model.client import ModelHostClient


def _seed_oga_db(db_path: Path, count: int = 2) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            CREATE TABLE assets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL
            )
            """
        )
        for i in range(count):
            conn.execute(
                "INSERT INTO assets (url, title) VALUES (?, ?)",
                (f"https://opengameart.org/content/item-{i}", f"Item {i}"),
            )
        conn.commit()
    finally:
        conn.close()


def test_load_settings_reads_model_host_timeout(tmp_path: Path) -> None:
    defaulted = load_settings({"DATA_DIR": str(tmp_path)})
    assert defaulted.model_host_timeout == DEFAULT_MODEL_HOST_TIMEOUT

    overridden = load_settings({"DATA_DIR": str(tmp_path), "MODEL_HOST_TIMEOUT": "150"})
    assert overridden.model_host_timeout == 150.0


def test_health_reports_missing_db(tmp_path: Path) -> None:
    settings = load_settings({"DATA_DIR": str(tmp_path), "MODEL_HOST_URL": "http://127.0.0.1:11434/v1/"})
    client = TestClient(create_app(settings))

    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["service"] == "gamefoundry"
    assert body["gameart"]["ready"] is False
    assert body["gameart"]["reason"] == "oga.db not found"
    assert body["modelHost"]["url"] == "http://127.0.0.1:11434/v1"
    assert body["status"] == "unavailable"
    assert body["references"]["ready"] is False


def test_health_reads_existing_oga_db(tmp_path: Path) -> None:
    _seed_oga_db(tmp_path / "oga.db", count=3)
    settings = load_settings({"DATA_DIR": str(tmp_path)})
    client = TestClient(create_app(settings))

    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["gameart"]["ready"] is True
    assert body["gameart"]["assetsCount"] == 3
    assert body["gameart"]["mediaCache"]["ready"] is False
    assert body["status"] == "ready"


@pytest.mark.parametrize("env", [{}, {"MODEL_HOST_URL": "  "}])
def test_no_model_is_the_normal_state(tmp_path: Path, env: dict[str, str]) -> None:
    _seed_oga_db(tmp_path / "oga.db")
    settings = load_settings({"DATA_DIR": str(tmp_path), **env})

    def never(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"called {request.url} with no model set")

    model = ModelHostClient.from_settings(settings, transport=httpx.MockTransport(never))
    client = TestClient(create_app(settings, model_client=model))

    health = client.get("/health").json()
    assert health["status"] == "ready"
    assert health["modelHost"] == {
        "available": False,
        "configured": False,
        "url": None,
        "models": [],
        "reason": "No model is set",
    }
    diagnostics = client.get("/api/diagnostics").json()
    assert "model-host-offline" not in [issue["id"] for issue in diagnostics["issues"]]
    providers = {p["id"]: p for p in diagnostics["providers"]["providers"]}
    provider = providers["local-model-host"]
    assert (provider["available"], provider["endpoint"]) == (False, None)

    chat = {"model": "gameart-prompt", "messages": [{"role": "user", "content": "Hello"}]}
    for answer in (
        client.get("/v1/models"),
        client.post("/v1/chat/completions", json=chat),
        client.post("/v1/chat/completions", json={**chat, "stream": True}),
    ):
        assert answer.status_code == 503
        assert answer.json()["error"] == {
            "message": "No model is set",
            "type": "model_host_unavailable",
            "code": "model_host_not_set",
        }


def test_a_model_that_is_set_and_silent_still_counts(tmp_path: Path) -> None:
    _seed_oga_db(tmp_path / "oga.db")
    settings = load_settings({"DATA_DIR": str(tmp_path), "MODEL_HOST_URL": "http://model.test/v1"})

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    model = ModelHostClient.from_settings(settings, transport=httpx.MockTransport(refuse))
    client = TestClient(create_app(settings, model_client=model))
    health = client.get("/health").json()
    assert health["status"] == "degraded"
    assert health["modelHost"]["configured"] is True
    diagnostics = client.get("/api/diagnostics").json()
    assert "model-host-offline" in [issue["id"] for issue in diagnostics["issues"]]
