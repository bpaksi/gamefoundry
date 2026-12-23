from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from src.config import Settings, load_settings
from src.gameart.ondemand import cache_asset_files


def test_ondemand_cache_downloads_catalog_file(gameart_env: tuple[Settings, object]) -> None:
    base_settings, _secret = gameart_env
    settings = load_settings(
        {
            "DATA_DIR": str(base_settings.data_dir),
            "HF_HOME": str(base_settings.hf_cache_dir),
            "GAMEFOUNDRY_ONDEMAND_CACHE": "true",
        }
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert "opengameart.org" in str(request.url)
        return httpx.Response(200, content=b"fake-png-bytes")

    report = cache_asset_files(settings, 1, transport=httpx.MockTransport(handler))
    assert report["failedCount"] == 0
    assert report["cachedFilesCount"] == 2
    cached = settings.hf_cache_dir / "assets" / "1" / "hound_preview.webp"
    assert cached.is_file()
    assert cached.read_bytes() == b"fake-png-bytes"


def test_cache_endpoint_requires_flag(api_client: TestClient) -> None:
    resp = api_client.post("/api/art/assets/1/cache")
    assert resp.status_code == 503
