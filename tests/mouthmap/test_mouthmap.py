"""Mouth maps (#30), with a fake Rhubarb. With RHUBARB_PATH set, one test uses the real one."""

from __future__ import annotations

import array
import asyncio
import hashlib
import math
import os
import subprocess
import sys
import time
import wave
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import imageio_ffmpeg
import pytest
from fastapi.testclient import TestClient

from src.config import load_settings
from src.main import create_app
from src.mouthmap import CallerGone, Limits, MouthMapError, MouthMaps
from tests.gameart.conftest import seed_full_oga_db

RATE = 8000


def recording(path: Path, seconds: float = 1.0, level: int = 8000) -> Path:
    tone = (int(level * math.sin(i / 5)) for i in range(int(RATE * seconds)))
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(array.array("h", tone).tobytes())
    return path


# Answers with two shapes over the sound's own length, and keeps the words it was given.
GOOD = """
import json, sys, wave
from pathlib import Path
args = sys.argv[1:]
with wave.open(args[-1]) as sound:
    assert (sound.getnchannels(), sound.getsampwidth()) == (1, 2)
    end = round(sound.getnframes() / sound.getframerate(), 2)
if "-d" in args:
    Path(HERE, "words").write_text(Path(args[args.index("-d") + 1]).read_text())
cues = [{"start": 0.0, "end": 0.4, "value": "X"}, {"start": 0.4, "end": end, "value": "B"}]
Path(args[args.index("-o") + 1]).write_text(json.dumps({"mouthCues": cues}))
"""


def fake_rhubarb(folder: Path, body: str = GOOD) -> Path:
    program = folder / "rhubarb"
    program.write_text(
        f"#!{sys.executable}\nimport sys\nHERE = {str(folder)!r}\n"
        "if '--version' in sys.argv:\n"
        "    print('Rhubarb Lip Sync version 1.14.0')\n    sys.exit()\n"
        f"{body}"
    )
    program.chmod(0o755)
    return program


class Rig:
    def __init__(self, tmp_path: Path, body: str = GOOD, **limits: Any) -> None:
        self.work = tmp_path / "work"
        self.work.mkdir()
        self.maps = MouthMaps(
            fake_rhubarb(tmp_path, body), limits=Limits(**limits), folder=self.work
        )
        settings = load_settings({"DATA_DIR": str(tmp_path)})
        self.client = TestClient(create_app(settings, mouth_maps=self.maps))

    def send(self, content: Any, kind: str = "audio/wav", **headers: str) -> httpx.Response:
        return self.client.post(
            "/api/mouth-map", content=content, headers={"content-type": kind, **headers}
        )

    def left_behind(self) -> list[Path]:
        return list(self.work.iterdir())


def test_a_recording_returns_its_shapes(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    sent = recording(tmp_path / "line.wav", 1.234).read_bytes()
    words = "Halt! Wer da?\nÉcoute."
    answer = rig.send(sent, **{"Mouth-Map-Words": quote(words)})
    assert answer.status_code == 200
    assert answer.json() == {
        "shapes": [
            {"shape": "X", "start": 0.0, "end": 0.4},
            {"shape": "B", "start": 0.4, "end": 1.234},
        ],
        "seconds": 1.234,
        "sha256": hashlib.sha256(sent).hexdigest(),
        "rhubarb": "1.14.0",
    }
    assert (tmp_path / "words").read_text() == "Halt! Wer da? Écoute."
    assert rig.left_behind() == []


@pytest.mark.parametrize(
    ("name", "codec", "kind"),
    [
        ("line.ogg", "libvorbis", "audio/ogg"),
        ("opus.ogg", "libopus", "audio/ogg; codecs=opus"),
        ("line.m4a", "aac", "audio/mp4"),
    ],
)
def test_ogg_and_m4a_work_too(tmp_path: Path, name: str, codec: str, kind: str) -> None:
    source = recording(tmp_path / "line.wav")
    made = tmp_path / name
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-i", str(source), "-c:a", codec]
    subprocess.run([*command, str(made)], check=True)
    answer = Rig(tmp_path).send(made.read_bytes(), kind)
    assert answer.status_code == 200
    assert answer.json()["seconds"] == pytest.approx(1.0, abs=0.1)


@pytest.mark.parametrize(
    ("name", "kind"), [("line.wav", "audio/wav"), ("line.m4a", "audio/mp4")]
)
def test_a_recording_cut_short_is_refused(tmp_path: Path, name: str, kind: str) -> None:
    source = recording(tmp_path / "whole.wav", 4)
    made = tmp_path / name
    # The index first, so a cut file still opens.
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-i", str(source)]
    subprocess.run(
        [*command, *(["-movflags", "+faststart"] if name.endswith("m4a") else []), str(made)],
        check=True,
    )
    whole = made.read_bytes()
    rig = Rig(tmp_path)
    assert rig.send(whole, kind).status_code == 200
    answer = rig.send(whole[: len(whole) // 2], kind)
    assert answer.status_code == 422
    assert "damaged" in answer.json()["detail"]


def test_a_wav_written_down_a_pipe_is_whole(tmp_path: Path) -> None:
    source = recording(tmp_path / "line.wav")
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-i", str(source), "-f", "wav", "-"]
    piped = subprocess.run(command, check=True, capture_output=True).stdout
    assert piped[4:8] == b"\xff" * 4
    answer = Rig(tmp_path).send(piped)
    assert (answer.status_code, answer.json()["seconds"]) == (200, 1.0)


def test_a_rhubarb_that_did_not_start_is_tried_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(tmp_path)
    starts = iter([(None, "Rhubarb is installed but does not start"), ("1.14.0", None)])
    monkeypatch.setattr("src.mouthmap._version", lambda _: next(starts))
    assert rig.maps.health()["available"] is False
    assert rig.maps.health()["available"] is False
    monkeypatch.setattr("src.mouthmap._TRY_AGAIN_AFTER", 0.0)
    assert [rig.maps.health()["available"] for _ in range(2)] == [True, True]


def _silent(folder: Path) -> bytes:
    return recording(folder / "silent.wav", level=0).read_bytes()


def _long(folder: Path) -> bytes:
    return recording(folder / "long.wav", 3).read_bytes()


@pytest.mark.parametrize(
    ("make", "kind", "status", "says"),
    [
        (_silent, "audio/wav", 422, "silent"),
        (_long, "audio/wav", 422, "longer than 2 seconds"),
        (lambda _: b"RIFFnothing", "audio/wav", 422, "damaged"),
        (lambda _: os.urandom(5000), "audio/mp4", 422, "damaged"),
        # A list of files to open is not a recording, whatever it is called.
        (lambda _: b"#EXTM3U\n#EXTINF:1,\n/etc/hostname\n", "audio/mp4", 422, "damaged"),
        (lambda _: b"x" * (1024 * 1024 + 1), "audio/wav", 413, "larger than 1 MB"),
        (lambda _: iter([b"x" * 700_000] * 2), "audio/wav", 413, "larger than 1 MB"),
        (lambda _: b"", "audio/wav", 400, "no recording"),
        (lambda _: b"x", "audio/flac", 415, "WAV, OGG or M4A"),
    ],
)
def test_a_recording_that_cannot_be_used_says_why(
    tmp_path: Path, make: Any, kind: str, status: int, says: str
) -> None:
    rig = Rig(tmp_path, sound_seconds=2, body_bytes=1024 * 1024)
    answer = rig.send(make(tmp_path), kind)
    assert answer.status_code == status
    assert says in answer.json()["detail"]
    assert rig.left_behind() == []
    # And the next one is not kept out.
    assert rig.send(recording(tmp_path / "next.wav").read_bytes()).status_code == 200


CUES = "import json\nfrom pathlib import Path\nPath(sys.argv[sys.argv.index('-o') + 1])"


@pytest.mark.parametrize(
    "body",
    [
        "print('boom', file=sys.stderr)\nsys.exit(1)\n",
        "",
        f"{CUES}.write_text('not json')\n",
        f"{CUES}.write_text('{{\"mouthCues\": []}}')\n",
        f"{CUES}.write_text(json.dumps({{'mouthCues': [dict(start=0, end=0.5, value='B')]}}))\n",
        f"{CUES}.write_text(json.dumps({{'mouthCues': [dict(start=0, end=1, value='Q')]}}))\n",
    ],
)
def test_a_rhubarb_that_fails_is_reported(tmp_path: Path, body: str) -> None:
    rig = Rig(tmp_path, body)
    answer = rig.send(recording(tmp_path / "line.wav").read_bytes())
    assert answer.status_code == 502
    assert answer.json()["detail"].startswith("Rhubarb ")
    assert rig.left_behind() == []


# Starts a program of its own, then both wait.
HANGS = """
import subprocess, time
from pathlib import Path
child = subprocess.Popen(["/bin/sleep", "60"])
Path(HERE, "child").write_text(str(child.pid))
time.sleep(60)
"""


def _running(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except FileNotFoundError:
        return False
    return state != "Z"


def _is_gone(pid: int) -> bool:
    end = time.monotonic() + 3
    while _running(pid) and time.monotonic() < end:
        time.sleep(0.02)
    return not _running(pid)


def test_a_run_that_takes_too_long_is_stopped_with_all_it_started(tmp_path: Path) -> None:
    rig = Rig(tmp_path, HANGS, run_seconds=1.5)
    answer = rig.send(recording(tmp_path / "line.wav").read_bytes())
    assert answer.status_code == 504
    assert "longer than 1.5 seconds" in answer.json()["detail"]
    assert _is_gone(int((tmp_path / "child").read_text()))
    assert rig.left_behind() == []


async def _body(content: bytes) -> AsyncIterator[bytes]:
    yield content


async def _here() -> bool:
    return False


def test_a_caller_who_leaves_stops_the_work(tmp_path: Path) -> None:
    rig = Rig(tmp_path, HANGS)
    sent = recording(tmp_path / "line.wav").read_bytes()

    async def gone() -> bool:
        return (tmp_path / "child").exists() and (tmp_path / "child").read_text() != ""

    async def go() -> None:
        with pytest.raises(CallerGone), rig.maps.turn():
            await rig.maps.make(_body(sent), input_format="wav", words="", gone=gone)

    asyncio.run(go())
    assert _is_gone(int((tmp_path / "child").read_text()))
    assert rig.left_behind() == []
    with rig.maps.turn():
        pass


def test_a_sender_who_stalls_gives_up_the_place(tmp_path: Path) -> None:
    rig = Rig(tmp_path, body_seconds=0.1)

    async def stalls() -> AsyncIterator[bytes]:
        yield b"RIFF"
        await asyncio.sleep(30)

    async def go() -> None:
        with pytest.raises(MouthMapError) as caught, rig.maps.turn():
            await rig.maps.make(stalls(), input_format="wav", words="", gone=_here)
        assert caught.value.status == 408

    asyncio.run(go())
    assert rig.left_behind() == []


def test_a_second_recording_waits_its_turn_and_health_still_answers(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    with rig.maps.turn():
        answer = rig.send(recording(tmp_path / "line.wav").read_bytes())
        assert answer.status_code == 429
        assert rig.client.get("/health").json()["mouthMap"]["available"] is True
    assert rig.send(recording(tmp_path / "line.wav").read_bytes()).status_code == 200


def test_words_are_capped_and_must_be_encoded(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    sent = recording(tmp_path / "line.wav").read_bytes()
    assert rig.send(sent, **{"Mouth-Map-Words": "a" * 2001}).status_code == 400
    assert rig.send(sent, **{"Mouth-Map-Words": "%ff%fe"}).status_code == 400


@pytest.mark.parametrize("missing", [None, "nowhere", "broken"])
def test_without_rhubarb_the_rest_is_ready(tmp_path: Path, missing: str | None) -> None:
    seed_full_oga_db(tmp_path / "oga.db")
    env = {"DATA_DIR": str(tmp_path)}
    if missing is not None:
        env["RHUBARB_PATH"] = str(tmp_path / missing)
        (tmp_path / "broken").write_text("not a program")
    client = TestClient(create_app(load_settings(env)))
    health = client.get("/health").json()
    assert health["status"] == "ready"
    assert health["mouthMap"]["available"] is False
    assert "Rhubarb" in health["mouthMap"]["reason"]
    answer = client.post("/api/mouth-map", content=b"x", headers={"content-type": "audio/wav"})
    assert answer.status_code == 503
    assert answer.json()["detail"] == health["mouthMap"]["reason"]


@pytest.mark.skipif(not os.environ.get("RHUBARB_PATH"), reason="needs the real Rhubarb")
def test_the_real_rhubarb_closes_the_mouth_in_a_pause(tmp_path: Path) -> None:
    source = recording(tmp_path / "a.wav", 1.0).read_bytes()[44:]
    path = tmp_path / "pause.wav"
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(source + bytes(RATE * 2 * 2) + source)
    maps = MouthMaps(Path(os.environ["RHUBARB_PATH"]))
    client = TestClient(create_app(load_settings({"DATA_DIR": str(tmp_path)}), mouth_maps=maps))
    answer = client.post(
        "/api/mouth-map", content=path.read_bytes(), headers={"content-type": "audio/wav"}
    )
    shapes = answer.json()["shapes"]
    assert (shapes[0]["start"], shapes[-1]["end"]) == (0.0, 4.0)
    assert any(s["shape"] == "X" and s["start"] < 2.0 < s["end"] for s in shapes)
