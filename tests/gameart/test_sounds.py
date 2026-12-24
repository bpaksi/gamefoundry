from __future__ import annotations

import io
import json
import sqlite3
import struct
import wave
import zipfile
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from src.config import Settings, load_settings
from src.gameart import ondemand, sounds
from src.main import create_app

SITE = "https://opengameart.org/sites/default/files"


def wav(seconds: float = 0.5) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(8000)
        handle.writeframes(struct.pack("<h", 900) * int(8000 * seconds))
    return out.getvalue()


def zipped(entries: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, body in entries.items():
            archive.writestr(name, body)
    return out.getvalue()


class Site:
    """Stands in for OpenGameArt and counts what was asked of it."""

    def __init__(self) -> None:
        self.answers: dict[str, httpx.Response | Callable[[], httpx.Response]] = {}
        self.asked: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(str(request.url))
        answer = self.answers.get(str(request.url), httpx.Response(404))
        return answer() if callable(answer) else answer


@pytest.fixture()
def site() -> Site:
    return Site()


@pytest.fixture()
def settings(gameart_env: tuple[Settings, Path]) -> Settings:
    base, _ = gameart_env
    return load_settings(
        {
            "DATA_DIR": str(base.data_dir),
            "HF_HOME": str(base.hf_cache_dir),
            "GAMEFOUNDRY_ONDEMAND_CACHE": "true",
        }
    )


@pytest.fixture()
def client(settings: Settings, site: Site) -> TestClient:
    app = create_app(settings)
    app.state.catalog_transport = httpx.MockTransport(site)
    return TestClient(app)


def list_files(settings: Settings, asset_id: int, *files: tuple[str, str]) -> None:
    listed = [{"name": name, "url": url, "size": "1.0 Mb"} for name, url in files]
    with sqlite3.connect(settings.db_path) as conn:
        conn.execute(
            "UPDATE assets SET files_json = ? WHERE id = ?", (json.dumps(listed), asset_id)
        )


def leftovers(settings: Settings, asset_id: int) -> list[str]:
    root = settings.hf_cache_dir / "assets" / str(asset_id)
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


def test_a_sound_downloads_alone_plays_and_is_kept(
    client: TestClient, site: Site, settings: Settings
) -> None:
    body = wav(0.5)
    site.answers[f"{SITE}/growl.wav"] = httpx.Response(200, content=body)
    url = "/api/art/assets/2/files/growl.wav"

    assert client.get(url).status_code == 404  # Without `fetch` nothing changes.
    assert site.asked == []

    first = client.get(url, params={"fetch": "true"})
    assert first.status_code == 200
    assert first.content == body
    assert first.headers["content-type"] == "audio/wav"
    assert client.get(url, params={"fetch": "true"}).content == body
    assert site.asked == [f"{SITE}/growl.wav"]  # Once, and not bark.ogg with it.
    assert leftovers(settings, 2) == ["growl.wav"]


def test_a_player_can_seek(client: TestClient, site: Site) -> None:
    body = wav(0.5)
    site.answers[f"{SITE}/growl.wav"] = httpx.Response(200, content=body)
    answer = client.get(
        "/api/art/assets/2/files/growl.wav?fetch=true", headers={"Range": "bytes=100-199"}
    )
    assert answer.status_code == 206
    assert answer.content == body[100:200]


def test_length_is_known_once_a_sound_is_here(client: TestClient, site: Site) -> None:
    site.answers[f"{SITE}/growl.wav"] = httpx.Response(200, content=wav(1.5))

    def growl() -> dict:
        answer = client.get("/api/art/assets/2/sounds").json()
        return next(s for s in answer["sounds"] if s["name"] == "growl.wav")

    assert (growl()["cached"], growl()["seconds"]) == (False, None)
    assert client.get(growl()["streamUrl"]).status_code == 200
    assert (growl()["cached"], growl()["seconds"]) == (True, 1.5)


def test_a_damaged_sound_has_no_length_but_still_lists(client: TestClient) -> None:
    # bark.ogg is in the cache as bytes that only start like an ogg.
    answer = client.get("/api/art/assets/2/sounds").json()
    bark = next(s for s in answer["sounds"] if s["name"] == "bark.ogg")
    assert bark["cached"] is True
    assert bark["seconds"] is None


def test_a_zip_opens_and_one_sound_plays(
    client: TestClient, site: Site, settings: Settings
) -> None:
    list_files(settings, 5, ("pack.zip", f"{SITE}/pack.zip"), ("more.7z", f"{SITE}/more.7z"))
    low, high = wav(0.25), wav(0.75)
    site.answers[f"{SITE}/pack.zip"] = httpx.Response(
        200,
        content=zipped(
            {
                "wind/low & slow.wav": low,
                "wind/high.wav": high,
                "readme.txt": b"hello",
                "__MACOSX/wind/._high.wav": b"junk",
            }
        ),
    )

    closed = client.get("/api/art/assets/5/sounds").json()
    assert closed["sounds"] == []
    assert [(a["name"], a["state"]) for a in closed["archives"]] == [
        ("pack.zip", "closed"),
        ("more.7z", "unsupported"),
    ]
    assert site.asked == []

    opened = client.get("/api/art/assets/5/sounds", params={"open": "pack.zip"}).json()
    assert [s["name"] for s in opened["sounds"]] == ["wind/low & slow.wav", "wind/high.wav"]
    assert opened["archives"][0]["state"] == "open"
    assert leftovers(settings, 5) == ["pack.zip"]  # Listing unpacks nothing.

    assert client.get(opened["sounds"][0]["streamUrl"]).content == low
    again = client.get("/api/art/assets/5/sounds").json()["sounds"]
    assert [(s["cached"], s["seconds"]) for s in again] == [(True, 0.25), (False, None)]
    assert site.asked == [f"{SITE}/pack.zip"]


def test_a_zip_cannot_choose_where_a_sound_lands(
    client: TestClient, site: Site, settings: Settings
) -> None:
    list_files(settings, 5, ("pack.zip", f"{SITE}/pack.zip"))
    name = "../../../../escaped.wav"
    site.answers[f"{SITE}/pack.zip"] = httpx.Response(200, content=zipped({name: wav(0.1)}))
    before = {p for p in settings.data_dir.parent.rglob("*") if p.is_file()}

    answer = client.get(
        "/api/art/assets/5/files/pack.zip", params={"member": name, "fetch": "true"}
    )
    assert answer.status_code == 200
    root = settings.hf_cache_dir / "assets" / "5"
    added = {p for p in settings.data_dir.parent.rglob("*") if p.is_file()} - before
    assert len(added) == 2
    assert all(p.resolve().is_relative_to(root.resolve()) for p in added)


def test_unpacked_size_is_counted_not_believed(
    client: TestClient, site: Site, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    list_files(settings, 5, ("pack.zip", f"{SITE}/pack.zip"))
    body = bytearray(zipped({"bomb.wav": b"\0" * 400_000}))
    # Claim one byte in both headers of the zip.
    for magic, offset in ((b"PK\x03\x04", 22), (b"PK\x01\x02", 24)):
        at = body.index(magic) + offset
        body[at : at + 4] = struct.pack("<I", 1)
    assert len(body) < 5_000
    monkeypatch.setattr(sounds, "MAX_ONDEMAND_FILE_BYTES", 100_000)
    site.answers[f"{SITE}/pack.zip"] = httpx.Response(200, content=bytes(body))

    answer = client.get(
        "/api/art/assets/5/files/pack.zip", params={"member": "bomb.wav", "fetch": "true"}
    )
    assert answer.status_code in (413, 422)
    assert leftovers(settings, 5) == ["pack.zip"]


def test_an_honest_but_huge_entry_is_refused(
    client: TestClient, site: Site, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    list_files(settings, 5, ("pack.zip", f"{SITE}/pack.zip"))
    monkeypatch.setattr(sounds, "MAX_ONDEMAND_FILE_BYTES", 100_000)
    site.answers[f"{SITE}/pack.zip"] = httpx.Response(
        200, content=zipped({"long.wav": b"\0" * 400_000})
    )
    answer = client.get(
        "/api/art/assets/5/files/pack.zip", params={"member": "long.wav", "fetch": "true"}
    )
    assert answer.status_code == 413
    assert "long.wav" in answer.json()["detail"]
    assert leftovers(settings, 5) == ["pack.zip"]


def test_a_locked_or_damaged_entry_says_so(
    client: TestClient, site: Site, settings: Settings
) -> None:
    list_files(settings, 5, ("locked.zip", f"{SITE}/locked.zip"), ("bad.zip", f"{SITE}/bad.zip"))
    locked = bytearray(zipped({"a.wav": wav(0.1)}))
    for magic, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        locked[locked.index(magic) + offset] |= 1
    damaged = bytearray(zipped({"a.wav": wav(0.1)}))
    at = damaged.index(b"a.wav") + 5
    damaged[at : at + 8] = b"\xff" * 8
    site.answers[f"{SITE}/locked.zip"] = httpx.Response(200, content=bytes(locked))
    site.answers[f"{SITE}/bad.zip"] = httpx.Response(200, content=bytes(damaged))

    for name, word in (("locked.zip", "password"), ("bad.zip", "unpacked")):
        answer = client.get(
            f"/api/art/assets/5/files/{name}", params={"member": "a.wav", "fetch": "true"}
        )
        assert answer.status_code == 422
        assert word in answer.json()["detail"]
    assert leftovers(settings, 5) == ["bad.zip", "locked.zip"]


def _timeout() -> httpx.Response:
    raise httpx.ReadTimeout("slow")


@pytest.mark.parametrize(
    ("answer", "status", "word"),
    [
        (httpx.Response(404), 502, "404"),
        (httpx.Response(200, html="<p>Log in</p>"), 502, "web page"),
        (httpx.Response(200, content=b""), 502, "empty"),
        (_timeout, 502, "did not answer"),
        (httpx.Response(302, headers={"location": "https://example.com/x.wav"}), 502, "own site"),
        (httpx.Response(302, headers={"location": "http://127.0.0.1/x.wav"}), 502, "own site"),
        (httpx.Response(200, content=b"x" * 2_000), 413, "too large"),
        (
            httpx.Response(200, stream=httpx.ByteStream(b"x" * 2_000)),
            413,
            "too large",
        ),
    ],
)
def test_a_file_the_site_cannot_give_says_why_and_leaves_nothing(
    client: TestClient,
    site: Site,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    answer: httpx.Response,
    status: int,
    word: str,
) -> None:
    monkeypatch.setattr(ondemand, "MAX_ONDEMAND_FILE_BYTES", 1_000)
    site.answers[f"{SITE}/growl.wav"] = answer
    got = client.get("/api/art/assets/2/files/growl.wav?fetch=true")
    assert got.status_code == status
    assert word in got.json()["detail"]
    assert leftovers(settings, 2) == []


def test_a_zip_that_is_not_one_is_not_kept(
    client: TestClient, site: Site, settings: Settings
) -> None:
    list_files(settings, 5, ("pack.zip", f"{SITE}/pack.zip"))
    site.answers[f"{SITE}/pack.zip"] = httpx.Response(200, content=b"not a zip")
    answer = client.get("/api/art/assets/5/sounds", params={"open": "pack.zip"})
    assert answer.status_code == 502
    assert leftovers(settings, 5) == []


def test_only_listed_sounds_can_be_fetched(client: TestClient, site: Site) -> None:
    def status(path: str, **params: str) -> int:
        return client.get(f"/api/art/assets/{path}", params=params).status_code

    assert status("2/files/other.wav", fetch="true") == 404
    assert status("999/files/growl.wav", fetch="true") == 404
    assert status("999/sounds") == 404
    assert status("1/files/hound_preview.webp", fetch="true") == 415
    assert status("2/files/growl.wav", member="a.wav", fetch="true") == 415
    assert status("2/sounds", open="growl.wav") == 415
    assert status("2/files/..%2Fgrowl.wav", fetch="true") == 400
    assert site.asked == []


def test_downloads_can_be_turned_off(api_client: TestClient) -> None:
    answer = api_client.get("/api/art/assets/2/files/growl.wav?fetch=true")
    assert answer.status_code == 503
    # What is already here still plays.
    assert api_client.get("/api/art/assets/2/files/bark.ogg?fetch=true").status_code == 200
