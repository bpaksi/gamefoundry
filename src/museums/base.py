"""What a museum has to be able to do, and the shape every one answers in."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from src.gameart.attribution import build_attribution

TIMEOUT_SECONDS = 10.0
MAX_ANSWER_BYTES = 2 * 1024 * 1024


class MuseumError(Exception):
    """A museum did not answer, or not usefully."""


class WorkNotFoundError(MuseumError):
    """There is no such work, or the museum does not mark it public domain with a picture."""


@dataclass(frozen=True)
class Work:
    id: str
    title: str
    artist: str
    date: str
    kind: str
    credit: str
    url: str
    picture_url: str


@dataclass(frozen=True)
class Found:
    total: int
    works: list[Work] = field(default_factory=list)


class Museum(Protocol):
    """One museum. It returns only works the museum itself marks public domain."""

    id: str
    name: str

    async def search(self, client: httpx.AsyncClient, q: str, limit: int, offset: int) -> Found: ...

    async def work(self, client: httpx.AsyncClient, work_id: str) -> Work: ...


async def ask(client: httpx.AsyncClient, method: str, url: str, **options: Any) -> Any:
    """One JSON answer. Redirects are refused, so a request stays on the museum's own host."""
    try:
        async with client.stream(method, url, **options) as response:
            if response.status_code == 404:
                raise WorkNotFoundError("No such work")
            if response.status_code != 200:
                raise MuseumError(f"answered HTTP {response.status_code}")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > MAX_ANSWER_BYTES:
                    raise MuseumError("sent too large an answer")
            return httpx.Response(200, content=bytes(body)).json()
    except httpx.TimeoutException as exc:
        raise MuseumError("took too long to answer") from exc
    except httpx.HTTPError as exc:
        raise MuseumError(f"could not be reached ({type(exc).__name__})") from exc
    except ValueError as exc:
        raise MuseumError("sent an answer that cannot be read") from exc


def serialize(museum: Museum, work: Work) -> dict[str, Any]:
    """A work in the shape of an open-art result, with what only a museum knows beside it."""
    licenses = ["CC0"]
    return {
        "id": work.id,
        "museum": museum.id,
        "title": work.title,
        "artist": work.artist,
        "date": work.date,
        "credit": work.credit,
        "artType": work.kind,
        "modality": "image",
        "author": work.artist,
        "description": "",
        "url": work.url,
        "sourceRepo": museum.id,
        "tags": [],
        "licenses": licenses,
        "attribution": build_attribution(work.title, work.artist, licenses, work.url),
        "previewUrls": [work.picture_url],
        "pictureUrl": work.picture_url,
        "files": [],
        "workUrl": f"/api/museums/{museum.id}/works/{work.id}",
    }
