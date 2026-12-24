"""Museum search (#23). Recorded answers only: no test calls a museum."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from src.config import load_settings
from src.main import create_app
from src.museums import Museums
from src.museums.base import MAX_ANSWER_BYTES, Found, MuseumError, Work, WorkNotFoundError

# Recorded from api.artic.edu on 2026-12-24.
IN_THE_SEA = {
    "id": 110507,
    "title": "In the Sea",
    "date_display": "1883",
    "credit_line": "Joseph Winterbotham Collection",
    "is_public_domain": True,
    "artwork_type_title": "Painting",
    "artist_title": "Arnold Böcklin",
    "image_id": "fa81bfb9-5a07-5e3c-33b4-4efde68981c8",
}
PICTURE = (
    "https://www.artic.edu/iiif/2/fa81bfb9-5a07-5e3c-33b4-4efde68981c8/full/843,/0/default.jpg"
)


def _client(tmp_path: Path, handler: Any = None, museums: Museums | None = None) -> TestClient:
    settings = load_settings({"DATA_DIR": str(tmp_path)})
    return TestClient(
        create_app(settings, museums=museums or Museums(transport=httpx.MockTransport(handler)))
    )


def _answer(*records: dict[str, Any], total: int = 59293) -> httpx.Response:
    return httpx.Response(200, json={"pagination": {"total": total}, "data": list(records)})


def test_a_search_returns_works_and_sends_only_the_words(tmp_path: Path) -> None:
    asked: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return _answer(IN_THE_SEA)

    body = _client(tmp_path, handler).get(
        "/api/museums/search", params={"q": " storm at sea ", "limit": 1, "offset": 3}
    ).json()
    assert (body["total"], body["hasMore"], body["errors"]) == (1_000, True, [])
    (work,) = body["items"]
    assert work["attribution"]["required"] is False
    expected = {
        "id": "110507",
        "museum": "artic",
        "title": "In the Sea",
        "artist": "Arnold Böcklin",
        "date": "1883",
        "credit": "Art Institute of Chicago, Joseph Winterbotham Collection",
        "licenses": ["CC0"],
        "url": "https://www.artic.edu/artworks/110507",
        "previewUrls": [PICTURE],
        "pictureUrl": PICTURE,
        "files": [],
        "workUrl": "/api/museums/artic/works/110507",
    }
    assert {key: work[key] for key in expected} == expected

    (request,) = asked
    sent = json.loads(request.content)
    assert str(request.url) == "https://api.artic.edu/api/v1/artworks/search"
    assert request.headers["user-agent"] == "gamefoundry"
    assert sorted(sent) == ["fields", "from", "limit", "q", "query"]
    assert (sent["q"], sent["from"], sent["limit"]) == ("storm at sea", 3, 1)
    assert {"term": {"is_public_domain": True}} in sent["query"]["bool"]["filter"]
    assert "description" not in sent["fields"]


def test_the_last_page_stops_where_the_museum_does(tmp_path: Path) -> None:
    asked: list[tuple[int, int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent = json.loads(request.content)
        asked.append((sent["from"], sent["limit"]))
        return _answer(IN_THE_SEA)

    client = _client(tmp_path, handler)
    more = []
    for offset in (960, 990, 1000):
        body = client.get(
            "/api/museums/search", params={"q": "sea", "limit": 20, "offset": offset}
        ).json()
        assert (body["total"], body["errors"]) == (1_000, [])
        more.append(body["hasMore"])
    assert more == [True, False, False]
    assert asked == [(960, 20), (990, 10)]


def test_the_same_work_by_its_id(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/search"):
            return _answer(IN_THE_SEA)
        assert request.url.path == "/api/v1/artworks/110507"
        return httpx.Response(200, json={"data": IN_THE_SEA})

    client = _client(tmp_path, handler)
    (found,) = client.get("/api/museums/search", params={"q": "sea"}).json()["items"]
    assert client.get(found["workUrl"]).json() == found


@pytest.mark.parametrize(
    "change",
    [
        {"is_public_domain": False},
        {"is_public_domain": None},
        {"image_id": None},
        {"image_id": "../../elsewhere"},
    ],
)
def test_a_work_that_cannot_be_used_is_never_returned(
    tmp_path: Path, change: dict[str, Any]
) -> None:
    record = {**IN_THE_SEA, **change}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/search"):
            return _answer(record, IN_THE_SEA)
        return httpx.Response(200, json={"data": record})

    client = _client(tmp_path, handler)
    items = client.get("/api/museums/search", params={"q": "sea"}).json()["items"]
    assert [item["pictureUrl"] for item in items] == [PICTURE]
    assert client.get("/api/museums/artic/works/110507").status_code == 404


def test_an_unknown_work_or_museum_is_404_and_asks_nothing(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/artworks/1"
        return httpx.Response(404, json={"error": "Not found"})

    client = _client(tmp_path, handler)
    for path in ("artic/works/1", "artic/works/abc", "artic/works/..%2F1", "louvre/works/1"):
        assert client.get(f"/api/museums/{path}").status_code == 404
    assert client.get(f"/api/museums/artic/works/{'0' * 40}").status_code == 404


def _refused(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("refused", request=request)


@pytest.mark.parametrize(
    "handler",
    [
        _refused,
        lambda request: httpx.Response(500),
        lambda request: httpx.Response(302, headers={"location": "https://elsewhere.test/"}),
        lambda request: httpx.Response(200, text="<html>"),
        lambda request: httpx.Response(200, json={"data": "nothing"}),
        lambda request: httpx.Response(200, content=b"x" * (MAX_ANSWER_BYTES + 1)),
    ],
)
def test_a_museum_that_fails_says_so(tmp_path: Path, handler: Any) -> None:
    client = _client(tmp_path, handler)
    before = client.get("/health").json()
    assert before["museums"]["artic"]["available"] is None
    assert before["museums"]["artic"]["reason"] == "Not asked yet"

    body = client.get("/api/museums/search", params={"q": "sea"})
    assert body.status_code == 200
    assert body.json()["items"] == []
    (error,) = body.json()["errors"]
    assert error["museum"] == "artic"
    assert error["reason"].startswith("Art Institute of Chicago ")

    after = client.get("/health").json()
    assert after["museums"]["artic"]["available"] is False
    assert after["museums"]["artic"]["reason"] == error["reason"]
    assert after["status"] == before["status"]
    assert client.get("/api/museums/artic/works/1").status_code == 502


class FakeMuseum:
    def __init__(self, name: str, behave: str) -> None:
        self.id = self.name = name
        self._behave = behave

    async def search(self, client: httpx.AsyncClient, q: str, limit: int, offset: int) -> Found:
        if self._behave == "hang":
            await asyncio.sleep(30)
        if self._behave == "fail":
            raise MuseumError("answered HTTP 500")
        return Found(total=1, works=[Work("1", q, "", "", "Print", self.name, "", "")])

    async def work(self, client: httpx.AsyncClient, work_id: str) -> Work:
        raise WorkNotFoundError("No such work")


@pytest.mark.parametrize("behave", ["hang", "fail"])
def test_one_museum_failing_leaves_the_others(tmp_path: Path, behave: str) -> None:
    museums = Museums([FakeMuseum("good", "answer"), FakeMuseum("bad", behave)], timeout=0.05)
    client = _client(tmp_path, museums=museums)
    body = client.get("/api/museums/search", params={"q": "sea"}).json()
    assert [item["museum"] for item in body["items"]] == ["good"]
    assert [error["museum"] for error in body["errors"]] == ["bad"]
    health = client.get("/health").json()["museums"]
    assert (health["good"]["available"], health["bad"]["available"]) == (True, False)
    # A work that is not there is an answer, not a failure.
    assert client.get("/api/museums/good/works/9").status_code == 404
    assert client.get("/health").json()["museums"]["good"]["available"] is True


def test_an_empty_search_is_refused(tmp_path: Path) -> None:
    client = _client(tmp_path, _refused)
    assert client.get("/api/museums/search").status_code == 422
    assert client.get("/api/museums/search", params={"q": "  "}).status_code == 400
