"""The Art Institute of Chicago's open API, which needs no key. https://api.artic.edu/docs/"""

from __future__ import annotations

import re
from typing import Any

import httpx

from src.museums.base import Found, MuseumError, Work, WorkNotFoundError, ask

API = "https://api.artic.edu/api/v1/artworks"
# The width the museum asks others to use, since it has most of them ready.
PICTURE = "https://www.artic.edu/iiif/2/{image}/full/843,/0/default.jpg"
# `description` is left out: the museum licenses it CC-BY, and the rest CC0.
FIELDS = (
    "id,title,artist_title,date_display,credit_line,is_public_domain,image_id,artwork_type_title"
)
# The museum answers 403 to anything past this, whatever its total says (seen 2026-12-24).
LAST_RESULT = 1_000
_IMAGE_ID = re.compile(r"[0-9a-f-]{36}")
_WORK_ID = re.compile(r"[0-9]{1,10}")


class ArtInstituteOfChicago:
    id = "artic"
    name = "Art Institute of Chicago"

    async def search(self, client: httpx.AsyncClient, q: str, limit: int, offset: int) -> Found:
        limit = min(limit, LAST_RESULT - offset)
        if limit <= 0:
            return Found(total=LAST_RESULT)
        body = await ask(
            client,
            "POST",
            f"{API}/search",
            json={
                "q": q,
                "from": offset,
                "limit": limit,
                "fields": FIELDS,
                "query": {
                    "bool": {
                        "filter": [
                            {"term": {"is_public_domain": True}},
                            {"exists": {"field": "image_id"}},
                        ]
                    }
                },
            },
        )
        try:
            total = int(body["pagination"]["total"])
            works = [_work(record) for record in body["data"]]
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise MuseumError("sent an answer that cannot be read") from exc
        return Found(total=min(total, LAST_RESULT), works=[work for work in works if work])

    async def work(self, client: httpx.AsyncClient, work_id: str) -> Work:
        if not _WORK_ID.fullmatch(work_id):
            raise WorkNotFoundError("No such work")
        body = await ask(client, "GET", f"{API}/{work_id}", params={"fields": FIELDS})
        try:
            found = _work(body["data"])
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise MuseumError("sent an answer that cannot be read") from exc
        if found is None:
            raise WorkNotFoundError("Not a public-domain work with a picture")
        return found


def _work(record: dict[str, Any]) -> Work | None:
    """The record as a work, or None unless the museum marks it public domain and has a picture."""
    image = record.get("image_id")
    if record.get("is_public_domain") is not True or not isinstance(image, str):
        return None
    if not _IMAGE_ID.fullmatch(image):
        return None

    def text(key: str) -> str:
        return str(record.get(key) or "").strip()

    number = int(record["id"])
    credit = text("credit_line")
    name = ArtInstituteOfChicago.name
    return Work(
        id=str(number),
        title=text("title") or "Untitled",
        artist=text("artist_title"),
        date=text("date_display"),
        kind=text("artwork_type_title") or "Artwork",
        credit=f"{name}, {credit}" if credit else name,
        url=f"https://www.artic.edu/artworks/{number}",
        picture_url=PICTURE.format(image=image),
    )
