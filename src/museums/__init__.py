"""Public-domain works from museums (#23)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from itertools import chain, zip_longest
from typing import Any

import httpx

from src.museums.artic import ArtInstituteOfChicago
from src.museums.base import (
    TIMEOUT_SECONDS,
    Found,
    Museum,
    MuseumError,
    WorkNotFoundError,
    serialize,
)

__all__ = ["Museums", "MuseumError", "WorkNotFoundError"]

logger = logging.getLogger(__name__)


class Museums:
    """The museums that can be searched, and how each last answered."""

    def __init__(
        self,
        museums: Sequence[Museum] | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = TIMEOUT_SECONDS,
    ) -> None:
        self._museums = {m.id: m for m in (museums or [ArtInstituteOfChicago()])}
        self._transport = transport
        self._timeout = timeout
        self._last: dict[str, dict[str, Any]] = {}

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=self._transport,
            timeout=self._timeout,
            follow_redirects=False,
            # Says what kind of program asks, and nothing about who runs it.
            headers={"User-Agent": "gamefoundry", "Accept": "application/json"},
        )

    def _note(self, museum: Museum, reason: str | None) -> None:
        self._last[museum.id] = {
            "available": reason is None,
            "checkedAt": datetime.now(UTC).isoformat(timespec="seconds"),
            **({"reason": reason} if reason else {}),
        }

    def health(self) -> dict[str, Any]:
        """How each museum last answered. Nothing is asked for this."""
        unasked = {"available": None, "checkedAt": None, "reason": "Not asked yet"}
        return {
            museum.id: {"name": museum.name, **self._last.get(museum.id, unasked)}
            for museum in self._museums.values()
        }

    async def search(self, q: str, *, limit: int, offset: int) -> dict[str, Any]:
        """Every museum at once. One that fails is in `errors`, and the others still answer."""

        async def one(museum: Museum) -> Found | MuseumError:
            try:
                async with asyncio.timeout(self._timeout):
                    found = await museum.search(client, q, limit, offset)
            except TimeoutError:
                failure = MuseumError("took too long to answer")
            except MuseumError as exc:
                failure = exc
            else:
                self._note(museum, None)
                return found
            logger.warning("%s %s", museum.name, failure)
            self._note(museum, f"{museum.name} {failure}")
            return failure

        museums = list(self._museums.values())
        async with self._client() as client:
            answers = await asyncio.gather(*(one(museum) for museum in museums))

        lists: list[list[dict[str, Any]]] = []
        errors: list[dict[str, str]] = []
        total = 0
        more = False
        for museum, answer in zip(museums, answers, strict=True):
            if isinstance(answer, MuseumError):
                errors.append({"museum": museum.id, "reason": f"{museum.name} {answer}"})
                continue
            total += answer.total
            more = more or offset + limit < answer.total
            lists.append([serialize(museum, work) for work in answer.works])
        # One from each in turn, so no museum fills the top of the list.
        items = [item for item in chain.from_iterable(zip_longest(*lists)) if item is not None]
        return {
            "query": q,
            "total": total,
            "limit": limit,
            "offset": offset,
            "hasMore": more,
            "items": items,
            "errors": errors,
        }

    async def work(self, museum_id: str, work_id: str) -> dict[str, Any]:
        museum = self._museums.get(museum_id)
        if museum is None:
            raise WorkNotFoundError(f"There is no museum '{museum_id}'")
        try:
            async with self._client() as client, asyncio.timeout(self._timeout):
                found = await museum.work(client, work_id)
        except WorkNotFoundError:
            raise
        except (TimeoutError, MuseumError) as exc:
            reason = "took too long to answer" if isinstance(exc, TimeoutError) else str(exc)
            logger.warning("%s %s", museum.name, reason)
            self._note(museum, f"{museum.name} {reason}")
            raise MuseumError(f"{museum.name} {reason}") from exc
        self._note(museum, None)
        return serialize(museum, found)
