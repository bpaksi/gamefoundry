"""Sound search for a beat (#28)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from scripts.beat_sounds import report
from src.config import load_settings
from src.gameart.sound_search import is_loop, licence_marks, number_forms
from src.main import create_app
from tests.gameart.conftest import SAMPLE_ASSETS, seed_full_oga_db


def _sound(asset_id: int, title: str, art_type: str = "Sound Effect", **extra: Any) -> dict:
    return {
        "id": asset_id,
        "url": f"https://opengameart.org/content/{asset_id}",
        "title": title,
        "art_type": art_type,
        "licenses": ["CC0"],
        "files": [{"name": f"{asset_id}.ogg", "url": "", "size": "10 Kb"}],
        **extra,
    }


SOUNDS = [
    _sound(101, "Crowd cheering", description="A crowd in an arena."),
    _sound(102, "Crows at dusk", tags=["bird"]),
    _sound(103, "Raven call"),
    _sound(104, "Farm animals", description="A cow, a pig and a crow."),
    _sound(105, "Howling Peaks", "Music", description="Epic wind section."),
    _sound(106, "Wind howling through a door"),
    _sound(107, "Windmill theme", "Music"),
    _sound(108, "Swamp at night", tags=["ambience", "frogs"]),
    _sound(109, "Space station hum", tags=["ambient", "sci-fi"]),
    _sound(110, "Mists of the marsh", "Music", tags=["ambient"]),
    _sound(111, "Footstep on gravel"),
    _sound(112, "Thunderstorm loop", tags=["seamless"]),
    _sound(113, "Finished!", tags=["bell", "chime", "chimes"], description="A chime."),
    _sound(114, "Church bell", description="Recorded from the far side of a village square."),
]


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    seed_full_oga_db(tmp_path / "oga.db", SAMPLE_ASSETS + SOUNDS)
    settings = load_settings({"DATA_DIR": str(tmp_path), "GAMEFOUNDRY_ONDEMAND_CACHE": "true"})
    return TestClient(create_app(settings))


def search(client: TestClient, q: str | None, kind: str | None, **extra: Any) -> dict[str, Any]:
    params = {"q": q, "type": kind, **extra}
    answer = client.get(
        "/api/art/search", params={k: v for k, v in params.items() if v is not None}
    )
    assert answer.status_code == 200
    return answer.json()


def ids(body: dict[str, Any]) -> list[int]:
    return [item["id"] for item in body["items"]]


def test_the_word_beats_a_neighbour_and_a_longer_word(client: TestClient) -> None:
    # Title, then description, then a neighbour, then the start of "crowd".
    assert ids(search(client, "crow", "effects")) == [102, 104, 103, 101]


def test_the_word_in_the_title_beats_it_in_a_tag(client: TestClient) -> None:
    # Even when the tagged one has more of the neighbours.
    assert ids(search(client, "bell", "effects")) == [114, 113]


def test_entries_with_every_word_come_first(client: TestClient) -> None:
    found = ids(search(client, "wind howling", "audio"))
    assert found[:2] == [106, 105]
    assert found[-1] == 107


def test_plural_and_neighbours_are_found_by_the_new_types(client: TestClient) -> None:
    assert ids(search(client, "footsteps", "effects")) == [111]
    assert ids(search(client, "thunder", "effects")) == [112]
    # The word itself is a music track here, and the swamp comes before the space station.
    assert ids(search(client, "marsh ambience", "ambience")) == [110, 108]


def test_effects_ambience_and_music_can_each_be_searched_alone(client: TestClient) -> None:
    effects = ids(search(client, None, "effects", limit=100))
    ambience = search(client, None, "ambience", limit=100)
    music = ids(search(client, None, "music", limit=100))
    assert 101 in effects and not {108, 109} & set(effects)
    assert ids(ambience) == [3, 108, 109, 110]
    assert ambience["byModality"] == {"audio": 2, "sfx": 2}
    assert music == [3, 105, 107, 110]
    # Everything that is a sound is in one of them.
    assert {*effects, *ids(ambience), *music} == set(ids(search(client, None, "audio", limit=100)))


def test_the_older_types_keep_their_entries(client: TestClient) -> None:
    # "footsteps" never found "footstep" under `audio`, and an old caller's results do not grow.
    assert ids(search(client, "footsteps", "audio")) == []
    assert sorted(ids(search(client, "crow", "sfx"))) == [101, 102, 104]


def test_pages_agree_with_the_total(client: TestClient) -> None:
    whole = search(client, "crow", "effects")
    first = search(client, "crow", "effects", limit=3)
    rest = search(client, "crow", "effects", limit=3, offset=3)
    assert ids(first) + ids(rest) == ids(whole)
    assert (first["total"], first["hasMore"], rest["hasMore"]) == (4, True, False)


@pytest.mark.parametrize("kind", [None, "image", "2D Art", "image,music", "3d"])
def test_other_searches_keep_their_order_and_shape(client: TestClient, kind: str | None) -> None:
    from src.gameart.db import open_readonly_db
    from src.gameart.service import build_fts_query, expand_type_filters

    settings = client.app.state.settings
    kinds = expand_type_filters(kind)
    where = f" AND LOWER(a.art_type) IN ({', '.join('?' for _ in kinds)})" if kinds else ""
    with open_readonly_db(settings.db_path) as conn:
        rows = conn.execute(
            "SELECT a.id FROM assets a JOIN assets_fts ON assets_fts.rowid = a.id "
            f"WHERE assets_fts MATCH ?{where} ORDER BY bm25(assets_fts), a.id ASC",
            [build_fts_query("creature dog stone wind"), *kinds],
        ).fetchall()
    body = search(client, "creature dog stone wind", kind, limit=100)
    assert ids(body) == [row["id"] for row in rows]
    for item in body["items"]:
        assert ("sound" in item) == (item["modality"] in ("sfx", "audio"))


def test_each_sound_says_what_it_is(client: TestClient) -> None:
    by_id = {item["id"]: item["sound"] for item in search(client, None, "audio")["items"]}
    assert by_id[112] == {
        "playable": True,
        "packed": False,
        "loop": True,
        "category": "effects",
        "size": "10 Kb",
        "seconds": None,
        "licence": {"shareAlike": False, "gplOnly": False},
    }
    assert by_id[108]["category"] == "ambience"
    assert by_id[110]["category"] == "music"


def test_a_sound_that_cannot_be_fetched_is_not_playable(tmp_path: Path) -> None:
    packed = _sound(1, "Rain pack", files=[{"name": "rain.zip", "url": "", "size": "3 Mb"}])
    seed_full_oga_db(tmp_path / "oga.db", [packed, _sound(2, "Rain")])
    client = TestClient(create_app(load_settings({"DATA_DIR": str(tmp_path)})))
    found = {item["id"]: item["sound"] for item in search(client, "rain", "effects")["items"]}
    assert (found[1]["playable"], found[1]["packed"], found[1]["size"]) == (False, True, None)
    assert (found[2]["playable"], found[2]["packed"]) == (False, False)


@pytest.mark.parametrize(
    ("licenses", "share_alike", "gpl_only"),
    [
        (["CC0", "GPL 3.0"], False, False),
        (["CC-BY 4.0", "CC-BY-SA 4.0"], False, False),
        (["CC-BY-SA 3.0", "GPL 2.0"], True, False),
        (["CC-BY-SA 3.0"], True, False),
        (["GPL 2.0", "GPL 3.0"], False, True),
        ([], False, False),
    ],
)
def test_licence_marks(licenses: list[str], share_alike: bool, gpl_only: bool) -> None:
    assert licence_marks(licenses) == {"shareAlike": share_alike, "gplOnly": gpl_only}


def test_words() -> None:
    assert number_forms("footsteps") == ["footsteps", "footstep"]
    assert number_forms("crow") == ["crow", "crows"]
    assert number_forms("torches") == ["torches", "torch"]
    assert number_forms("berries") == ["berries", "berry"]
    assert number_forms("grass") == ["grass", "grasses"]
    assert is_loop("Rain (loopable)", []) and not is_loop("Loophole", [])


def test_the_beat_sound_report_shows_both_orders(client: TestClient) -> None:
    text = report(client.app.state.settings)
    assert "## crow" in text
    before, after = text.split("## crow")[1].split("## ")[0].split("After")
    assert "Crowd cheering" in before
    assert after.index("Crows at dusk") < after.index("Raven call")
