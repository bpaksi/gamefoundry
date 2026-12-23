from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from src.config import DEFAULT_MODEL_HOST_TIMEOUT, load_settings
from src.main import create_app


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
    assert body["status"] == "degraded"
