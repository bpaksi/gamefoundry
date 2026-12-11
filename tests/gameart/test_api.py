from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from src.config import Settings, load_settings
from src.main import create_app


def test_multimodal_search_returns_images_sfx_and_audio(api_client: TestClient) -> None:
    resp = api_client.get("/api/art/search", params={"q": "dog-like creature"})
    assert resp.status_code == 200
    body = resp.json()

    assert body["query"] == "dog-like creature"
    assert body["total"] == 4
    assert body["hasMore"] is False
    assert body["byModality"] == {"image": 2, "sfx": 1, "audio": 1}

    modalities = {item["modality"] for item in body["items"]}
    assert modalities == {"image", "sfx", "audio"}

    # Verify unrelated sci-fi laser asset was not returned
    titles = [item["title"] for item in body["items"]]
    assert "Starship Laser Blast" not in titles

    # Verify attribution, previewUrls, and file streamUrls are populated
    first = next(item for item in body["items"] if item["id"] == 1)
    assert first["licenses"] == ["CC-BY 4.0"]
    assert first["attribution"]["required"] is True
    assert "Alice Artist" in first["attribution"]["creditLine"]
    assert first["previewUrls"] == ["https://opengameart.org/sites/default/files/hound_sheet.png"]
    assert first["files"][0]["streamUrl"] == "/api/art/assets/1/files/hound_sheet.png"
    assert first["files"][0]["cached"] is True
    assert first["files"][1]["cached"] is False
    assert first["cacheStatus"] == {
        "cachedFilesCount": 1,
        "totalFilesCount": 2,
        "fullyCached": False,
    }


def test_search_filters_by_type_license_tags_and_pagination(api_client: TestClient) -> None:
    # Modality alias: image -> 2D Art, Concept Art, Texture
    resp_img = api_client.get("/api/art/search", params={"type": "image"})
    assert resp_img.status_code == 200
    img_body = resp_img.json()
    assert img_body["total"] == 3
    assert all(item["modality"] == "image" for item in img_body["items"])

    # Exact type filter (case-insensitive)
    resp_exact = api_client.get("/api/art/search", params={"type": "sound effect"})
    assert resp_exact.status_code == 200
    assert resp_exact.json()["total"] == 2

    # Comma-separated license filter
    resp_lic = api_client.get("/api/art/search", params={"license": "CC0,GPL 3.0"})
    assert resp_lic.status_code == 200
    lic_ids = {item["id"] for item in resp_lic.json()["items"]}
    assert lic_ids == {2, 4, 5}

    # Tag filter (multi-tag narrowing)
    resp_tags = api_client.get("/api/art/search", params={"tags": "dog,creature"})
    assert resp_tags.status_code == 200
    tag_ids = {item["id"] for item in resp_tags.json()["items"]}
    assert tag_ids == {1, 2, 6}

    # Pagination
    page1 = api_client.get("/api/art/search", params={"limit": 2, "offset": 0}).json()
    page2 = api_client.get("/api/art/search", params={"limit": 2, "offset": 2}).json()
    assert page1["total"] == 6
    assert len(page1["items"]) == 2
    assert page1["hasMore"] is True
    assert len(page2["items"]) == 2
    assert page2["hasMore"] is True
    assert {i["id"] for i in page1["items"]}.isdisjoint({i["id"] for i in page2["items"]})


def test_asset_detail_and_404(api_client: TestClient) -> None:
    resp = api_client.get("/api/art/assets/2")
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == 2
    assert body["modality"] == "sfx"
    assert body["attribution"]["required"] is False
    assert "CC0" in body["attribution"]["creditLine"]
    assert body["cacheStatus"] == {
        "cachedFilesCount": 1,
        "totalFilesCount": 2,
        "fullyCached": False,
    }

    missing = api_client.get("/api/art/assets/9999")
    assert missing.status_code == 404


def test_facets_endpoint(api_client: TestClient) -> None:
    resp = api_client.get("/api/art/facets")
    assert resp.status_code == 200
    body = resp.json()

    assert body["totalAssets"] == 6
    types_by_name = {entry["type"]: entry["count"] for entry in body["types"]}
    assert types_by_name["Sound Effect"] == 2
    assert types_by_name["2D Art"] == 1
    assert types_by_name["Music"] == 1

    licenses_by_name = {entry["license"]: entry["count"] for entry in body["licenses"]}
    assert licenses_by_name["CC0"] == 2
    assert licenses_by_name["CC-BY 4.0"] == 1
    assert licenses_by_name["OGA-BY 3.0"] == 1

    top_tags = {entry["tag"]: entry["count"] for entry in body["topTags"]}
    assert top_tags["creature"] == 4
    assert top_tags["dog"] == 3
    assert top_tags["fantasy"] == 3


def test_file_streaming_images_audio_and_missing(api_client: TestClient) -> None:
    # Layout 1: hf_cache/assets/{id}/{name} -> image/png
    png_resp = api_client.get("/api/art/assets/1/files/hound_sheet.png")
    assert png_resp.status_code == 200
    assert png_resp.headers["content-type"].startswith("image/png")
    assert png_resp.content.startswith(b"\x89PNG")

    # Layout 2: hf_cache/{id}/{name} -> audio/ogg
    ogg_resp = api_client.get("/api/art/assets/2/files/bark.ogg")
    assert ogg_resp.status_code == 200
    assert ogg_resp.headers["content-type"].startswith("audio/ogg")
    assert ogg_resp.content == b"OggSfakeoggbytes"

    # Layout 3: hf_cache/{name} -> audio/mpeg
    mp3_resp = api_client.get("/api/art/assets/3/files/creature_den.mp3")
    assert mp3_resp.status_code == 200
    assert mp3_resp.headers["content-type"].startswith("audio/mpeg")
    assert mp3_resp.content == b"ID3fakemp3bytes"

    # Listed in DB but not cached locally -> 404
    uncached = api_client.get("/api/art/assets/2/files/growl.wav")
    assert uncached.status_code == 404

    # Not listed on asset -> 404 (even if cached for another asset in root hf_cache)
    wrong_asset = api_client.get("/api/art/assets/1/files/creature_den.mp3")
    assert wrong_asset.status_code == 404

    # Unknown asset -> 404
    missing_asset = api_client.get("/api/art/assets/999/files/bark.ogg")
    assert missing_asset.status_code == 404


def test_file_streaming_blocks_path_traversal_and_symlink_escape(
    gameart_env: tuple[Settings, Path],
) -> None:
    settings, secret_file = gameart_env
    client = TestClient(create_app(settings))

    # Percent-encoded traversal reaches the route handler and must return 400
    encoded = client.get("/api/art/assets/1/files/..%2Fsecret.txt")
    assert encoded.status_code == 400

    # Raw traversal must never serve secret content
    raw_one = client.get("/api/art/assets/1/files/../secret.txt")
    assert raw_one.status_code in (400, 404)
    assert "TOP_SECRET_DATA" not in raw_one.text

    raw_two = client.get("/api/art/assets/1/files/../../secret.txt")
    assert raw_two.status_code in (400, 404, 422)
    assert "TOP_SECRET_DATA" not in raw_two.text

    # Symlink inside hf_cache pointing outside hf_cache must be rejected with 400
    escape_link = settings.hf_cache_dir / "assets" / "1" / "hound_preview.webp"
    escape_link.symlink_to(secret_file)
    symlink_resp = client.get("/api/art/assets/1/files/hound_preview.webp")
    assert symlink_resp.status_code == 400
    assert "TOP_SECRET_DATA" not in symlink_resp.text


def test_endpoints_return_503_when_oga_db_missing(tmp_path: Path) -> None:
    settings = load_settings({"DATA_DIR": str(tmp_path)})
    client = TestClient(create_app(settings))

    assert client.get("/api/art/search").status_code == 503
    assert client.get("/api/art/facets").status_code == 503
    assert client.get("/api/art/assets/1").status_code == 503
    assert client.get("/api/art/assets/1/files/hound_sheet.png").status_code == 503
