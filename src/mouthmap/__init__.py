"""When each mouth shape shows in a recorded line, worked out by Rhubarb Lip Sync (#30).

Rhubarb is optional and runs on this machine. A recording is written to a private folder that is
removed after the answer, whatever the answer is.
"""

from __future__ import annotations

import array
import asyncio
import hashlib
import json
import logging
import os
import re
import signal
import subprocess
import tempfile
import time
import wave
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import imageio_ffmpeg

logger = logging.getLogger(__name__)

SHAPES = frozenset("ABCDEFGHX")
# What may come in, and the format ffmpeg is held to for it. Left to guess, it would follow the
# content, and some formats name other files to open.
INPUT_FORMATS = {
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/wave": "wav",
    "audio/ogg": "ogg",
    "audio/mp4": "mov",
    "audio/m4a": "mov",
    "audio/x-m4a": "mov",
}
RATE = 16_000
# The loudest 50 ms of a recording that holds a voice is well above this (-50 dB).
SILENT_BELOW = 100
_WINDOW = RATE // 20
# How often to look whether the caller is still there.
_LOOK_EVERY = 0.25
# How long a Rhubarb that did not start is left alone before it is tried again.
_TRY_AGAIN_AFTER = 60.0


@dataclass(frozen=True)
class Limits:
    body_bytes: int = 20 * 1024 * 1024
    body_seconds: float = 60
    sound_seconds: float = 60
    run_seconds: float = 180
    words: int = 2000


class MouthMapError(Exception):
    """Why there is no mouth map, with the HTTP status that fits."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class CallerGone(Exception):
    """The caller left before the answer was ready."""


@dataclass
class MouthMaps:
    """One mouth map at a time."""

    rhubarb: Path | None
    limits: Limits = field(default_factory=Limits)
    # Where the private folders go. The system's own place when it is not set.
    folder: Path | None = None
    _busy: bool = False
    _checked: tuple[tuple[str, int], str | None, str | None] | None = None
    _checked_at: float = 0.0

    def _look(self) -> tuple[str | None, str | None]:
        """Rhubarb's version, or why it cannot be used. One that starts is asked once."""
        if self.rhubarb is None:
            return None, "Rhubarb is not installed, so mouth maps are off"
        try:
            key = (str(self.rhubarb), self.rhubarb.stat().st_mtime_ns)
        except OSError:
            return None, f"There is no Rhubarb at {self.rhubarb}"
        known = self._checked is not None and self._checked[0] == key
        if known and self._checked[1] is None:
            # A slow moment must not turn mouth maps off until the next restart.
            known = time.monotonic() - self._checked_at < _TRY_AGAIN_AFTER
        if not known:
            self._checked = (key, *_version(self.rhubarb))
            self._checked_at = time.monotonic()
        return self._checked[1], self._checked[2]

    def health(self) -> dict[str, Any]:
        version, reason = self._look()
        if version is None:
            return {"available": False, "rhubarb": None, "reason": reason}
        return {"available": True, "rhubarb": version}

    @contextmanager
    def turn(self) -> Iterator[None]:
        """Hold the one place. A second recording is told to come back, not kept waiting."""
        _, reason = self._look()
        if reason is not None:
            raise MouthMapError(503, reason)
        if self._busy:
            raise MouthMapError(429, "Another mouth map is being made. Try again in a moment")
        self._busy = True
        try:
            yield
        finally:
            self._busy = False

    async def make(
        self,
        body: AsyncIterator[bytes],
        *,
        input_format: str,
        words: str,
        gone: Callable[[], Awaitable[bool]],
    ) -> dict[str, Any]:
        """The mouth map of one recording. Call it inside `turn`.

        `gone` says whether the caller has left. It is asked only once the body is in, since
        asking takes a message off the same line the body arrives on.
        """
        with tempfile.TemporaryDirectory(prefix="mouthmap-", dir=self.folder) as name:
            folder = Path(name)
            recording = folder / "recording"
            digest = await self._receive(body, recording)

            async def work() -> tuple[float, list[dict[str, Any]]]:
                sound = folder / "sound.wav"
                await self._convert(recording, sound, input_format, folder)
                seconds = await asyncio.to_thread(self._measure, sound)
                return seconds, await self._run_rhubarb(sound, words, seconds, folder)

            try:
                async with asyncio.timeout(self.limits.run_seconds):
                    seconds, shapes = await _unless(gone, asyncio.create_task(work()))
            except TimeoutError as exc:
                raise MouthMapError(
                    504, f"The mouth map took longer than {self.limits.run_seconds:g} seconds"
                ) from exc
        return {
            "shapes": shapes,
            "seconds": seconds,
            "sha256": digest,
            "rhubarb": self._look()[0],
        }

    async def _receive(self, body: AsyncIterator[bytes], dest: Path) -> str:
        digest = hashlib.sha256()
        size = 0
        try:
            # A sender that stalls would keep everyone else out.
            async with asyncio.timeout(self.limits.body_seconds):
                with dest.open("wb") as handle:
                    async for chunk in body:
                        size += len(chunk)
                        if size > self.limits.body_bytes:
                            raise too_large(self.limits)
                        digest.update(chunk)
                        handle.write(chunk)
        except TimeoutError as exc:
            raise MouthMapError(408, "The recording took too long to arrive") from exc
        if size == 0:
            raise MouthMapError(400, "There is no recording in the request")
        return digest.hexdigest()

    async def _convert(self, source: Path, dest: Path, input_format: str, folder: Path) -> None:
        """Any input as 16-bit mono WAV, cut just past the longest allowed."""
        with source.open("rb") as handle:
            start = handle.read(12)
        # A WAV written down a pipe gives its length as unknown. ffmpeg calls its end damage.
        unknown_length = start[4:] == b"\xff\xff\xff\xffWAVE" and input_format == "wav"
        code, said = await _run(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                *("-nostdin", "-v", "error"),
                # Without this a cut or damaged recording is read as far as it goes.
                *(() if unknown_length else ("-xerror",)),
                *("-protocol_whitelist", "file", "-f", input_format, "-i", str(source)),
                *("-map", "0:a:0", "-vn", "-sn", "-dn", "-t", f"{self.limits.sound_seconds + 1:g}"),
                *("-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le", "-f", "wav", str(dest)),
            ],
            folder,
        )
        if code != 0 or not dest.is_file():
            logger.warning("ffmpeg could not read a recording (%s): %s", code, said)
            raise MouthMapError(422, "This recording cannot be read. It may be damaged")

    def _measure(self, sound: Path) -> float:
        """The length in seconds. Refuses a recording that is empty, too long or silent."""
        try:
            with wave.open(str(sound), "rb") as opened:
                samples = array.array("h", opened.readframes(opened.getnframes()))
        except (wave.Error, EOFError, ValueError) as exc:
            raise MouthMapError(422, "This recording cannot be read. It may be damaged") from exc
        if not samples:
            raise MouthMapError(422, "This recording cannot be read. It may be damaged")
        seconds = len(samples) / RATE
        if seconds > self.limits.sound_seconds:
            raise MouthMapError(
                422, f"This recording is longer than {self.limits.sound_seconds:g} seconds"
            )
        windows = (samples[at : at + _WINDOW] for at in range(0, len(samples), _WINDOW))
        loudest = max((sum(s * s for s in window) / len(window)) ** 0.5 for window in windows)
        if loudest < SILENT_BELOW:
            raise MouthMapError(422, "This recording is silent")
        return round(seconds, 3)

    async def _run_rhubarb(
        self, sound: Path, words: str, seconds: float, folder: Path
    ) -> list[dict[str, Any]]:
        answer = folder / "shapes.json"
        command = [str(self.rhubarb), "-q", "-f", "json", "-o", str(answer)]
        if words:
            script = folder / "words.txt"
            script.write_text(words, encoding="utf-8")
            command += ["-d", str(script)]
        code, said = await _run([*command, str(sound)], folder)
        if code != 0:
            logger.warning("Rhubarb failed (%s): %s", code, said)
            raise MouthMapError(502, "Rhubarb could not make a mouth map of this recording")
        try:
            return _shapes(json.loads(answer.read_text(encoding="utf-8")), seconds)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.warning("Rhubarb gave an answer that cannot be used: %r", exc)
            raise MouthMapError(502, "Rhubarb gave an answer that cannot be used") from exc


async def _unless[T](gone: Callable[[], Awaitable[bool]], work: asyncio.Task[T]) -> T:
    """Wait for `work`. It is stopped, and cleaned up, when the caller leaves or time runs out."""
    try:
        while not (await asyncio.wait({work}, timeout=_LOOK_EVERY))[0]:
            if await gone():
                raise CallerGone()
        return work.result()
    finally:
        work.cancel()
        await asyncio.gather(work, return_exceptions=True)


def too_large(limits: Limits) -> MouthMapError:
    return MouthMapError(
        413, f"This recording is larger than {limits.body_bytes // (1024 * 1024)} MB"
    )


def _version(program: Path) -> tuple[str | None, str | None]:
    try:
        ran = subprocess.run(
            [str(program), "--version"], capture_output=True, text=True, timeout=5, check=True
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("Rhubarb at %s does not start: %s", program, exc)
        return None, "Rhubarb is installed but does not start"
    found = re.search(r"\d+\.\d+\.\d+", ran.stdout + ran.stderr)
    if found is None:
        return None, "Rhubarb is installed but does not give its version"
    return found.group(), None


async def _run(command: list[str], folder: Path) -> tuple[int, str]:
    """Run one program without a shell. It and all it started are gone when this returns."""
    log = folder / "log.txt"
    with log.open("wb") as handle:
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=handle,
                cwd=folder,
                env={"PATH": os.defpath, "LANG": "C.UTF-8", "TMPDIR": str(folder)},
                start_new_session=True,
            )
        except OSError as exc:
            logger.warning("%s did not start: %s", Path(command[0]).name, exc)
            raise MouthMapError(502, f"{Path(command[0]).name} could not be started") from exc
        try:
            code = await process.wait()
        finally:
            # On a time limit or a caller who left, this is what stops it.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await process.wait()
    with log.open("rb") as handle:
        return code, handle.read(500).decode("utf-8", "replace").strip()


def _shapes(answer: Any, seconds: float) -> list[dict[str, Any]]:
    """Rhubarb's cues, checked to follow each other and made to cover the whole recording."""
    shapes: list[dict[str, Any]] = []
    at = 0.0
    for cue in answer["mouthCues"]:
        start, end, shape = float(cue["start"]), float(cue["end"]), cue["value"]
        if shape not in SHAPES or abs(start - at) > 0.02 or end < start:
            raise ValueError(f"cue {cue} does not follow {at}")
        if end > start:
            shapes.append({"shape": shape, "start": round(at, 3), "end": round(end, 3)})
            at = end
    if not shapes or abs(at - seconds) > 0.1:
        raise ValueError(f"the cues end at {at} of {seconds}")
    if shapes[-1]["start"] >= seconds:
        raise ValueError("the last cue starts after the recording")
    shapes[-1]["end"] = seconds
    return shapes
