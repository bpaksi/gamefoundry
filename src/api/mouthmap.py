from __future__ import annotations

from urllib.parse import unquote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from starlette.requests import ClientDisconnect

from src.mouthmap import INPUT_FORMATS, CallerGone, MouthMapError, MouthMaps, too_large

router = APIRouter(tags=["mouth-map"])

WORDS_HEADER = "Mouth-Map-Words"


def _words(request: Request, limit: int) -> str:
    """The words, from a header so that a script never lands in an access log."""
    try:
        text = unquote(request.headers.get(WORDS_HEADER, ""), errors="strict")
    except UnicodeDecodeError as exc:
        raise MouthMapError(400, f"{WORDS_HEADER} must be percent-encoded UTF-8") from exc
    text = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    if len(text) > limit:
        raise MouthMapError(400, f"The words are longer than {limit} characters")
    return text


@router.post("/api/mouth-map")
async def mouth_map(request: Request) -> Response:
    """The mouth shapes of the recording in the request's body."""
    maps: MouthMaps = request.app.state.mouth_maps
    try:
        kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
        input_format = INPUT_FORMATS.get(kind)
        if input_format is None:
            raise MouthMapError(415, "Send a WAV, OGG or M4A recording with its Content-Type")
        words = _words(request, maps.limits.words)
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > maps.limits.body_bytes:
            raise too_large(maps.limits)
        with maps.turn():
            return JSONResponse(
                await maps.make(
                    request.stream(),
                    input_format=input_format,
                    words=words,
                    gone=request.is_disconnected,
                )
            )
    except MouthMapError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    except (ClientDisconnect, CallerGone):
        # Nobody is there to read this.
        return Response(status_code=499)
