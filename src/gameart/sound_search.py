"""Which sound suits a beat (#28): the words searched for, their order, and what a result says."""

from __future__ import annotations

import re
import sqlite3
from typing import Any

EFFECTS = "effects"
AMBIENCE = "ambience"
MUSIC = "music"

# The catalog has no ambience type, so these words in a tag or a title mark one.
AMBIENCE_WORDS = (
    "ambience",
    "ambiences",
    "ambiance",
    "ambient",
    "atmosphere",
    "atmospheric",
    "soundscape",
    "soundscapes",
)
LOOP_WORDS = frozenset({"loop", "loops", "looped", "looping", "loopable", "seamless"})

# Everyday sound words that find each other. A neighbour counts for less than the word itself.
_NEIGHBOURS: tuple[tuple[str, ...], ...] = (
    ("marsh", "swamp", "bog", "wetland"),
    ("thunder", "storm", "thunderstorm", "lightning"),
    ("wind", "gust", "breeze"),
    ("howl", "howling"),
    ("fire", "flame", "campfire", "fireplace", "bonfire"),
    ("crackle", "crackling"),
    ("crow", "raven", "caw"),
    ("bell", "chime"),
    ("crowd", "audience", "chatter"),
    ("door", "gate"),
    ("footstep", "step", "walking"),
    ("tavern", "inn", "pub"),
    ("rain", "raining", "downpour"),
    ("sea", "ocean", "waves"),
    ("river", "stream", "brook"),
    ("forest", "woods", "woodland"),
    ("cave", "cavern"),
    ("horse", "hooves", "gallop"),
    ("sword", "blade"),
)

_WORD_RE = re.compile(r"[^\W_]+", flags=re.UNICODE)


def words_of(text: str) -> set[str]:
    return {word.lower() for word in _WORD_RE.findall(text)}


def number_forms(word: str) -> list[str]:
    """The word with its singular or plural, itself first."""
    forms = [word]
    if len(word) < 3:
        return forms
    if word.endswith("ies") and len(word) > 4:
        forms.append(f"{word[:-3]}y")
    elif word.endswith(("ches", "shes", "sses", "xes")):
        forms.append(word[:-2])
    elif word.endswith("s") and not word.endswith("ss"):
        forms.append(word[:-1])
    elif word.endswith(("s", "x", "ch", "sh")):
        forms.append(f"{word}es")
    elif word.endswith("y") and word[-2] not in "aeiou":
        forms.append(f"{word[:-1]}ies")
    else:
        forms.append(f"{word}s")
    return forms


def neighbours(word: str) -> list[str]:
    own = set(number_forms(word))
    found: list[str] = []
    for group in _NEIGHBOURS:
        if own.intersection(group):
            for other in group:
                found += [form for form in number_forms(other) if form not in own]
    return list(dict.fromkeys(found))


def _any(words: list[str]) -> str:
    return " OR ".join(f'"{word}"' for word in words)


def match_query(words: list[str], *, widen: bool) -> str:
    """The FTS5 expression for the entries to consider.

    Without `widen` these are the entries the catalog search has always given for these words.
    """
    parts = [f'"{word}"*' for word in words]
    if widen:
        for word in words:
            parts += [f'"{form}"' for form in [*number_forms(word)[1:], *neighbours(word)]]
    return " OR ".join(dict.fromkeys(parts))


# How well one entry has one word, best first.
_TITLE = 5
_TAG = 4
_DESCRIPTION = 3
_NEIGHBOUR = 2
_WEAK = 1  # the start of a longer word, or a neighbour in the description


def word_strengths(conn: sqlite3.Connection, word: str) -> dict[int, int]:
    """Entry id to how well it has this word. An entry that lacks it is left out."""
    own = _any(number_forms(word))
    near = _any(neighbours(word))
    ladder = [(f'{{title tags_text description}} : ("{word}"*)', _WEAK)]
    if near:
        ladder.append((f"{{description}} : ({near})", _WEAK))
        ladder.append((f"{{title tags_text}} : ({near})", _NEIGHBOUR))
    ladder.append((f"{{description}} : ({own})", _DESCRIPTION))
    ladder.append((f"{{tags_text}} : ({own})", _TAG))
    ladder.append((f"{{title}} : ({own})", _TITLE))
    strengths: dict[int, int] = {}
    for query, strength in ladder:
        rows = conn.execute("SELECT rowid FROM assets_fts WHERE assets_fts MATCH ?", (query,))
        strengths.update((int(row[0]), strength) for row in rows)
    return strengths


def rank(
    conn: sqlite3.Connection, words: list[str], rows: list[sqlite3.Row]
) -> list[sqlite3.Row]:
    """Entries with every word first, then the better match, then effects before music.

    `rows` arrive in bm25 order, which settles whatever is still equal.
    """
    strengths = [word_strengths(conn, word) for word in words]

    def key(row: sqlite3.Row) -> tuple[int, int, bool]:
        found = [by_id.get(int(row["id"]), 0) for by_id in strengths]
        return found.count(0), -sum(found), str(row["art_type"]).lower() == "music"

    return sorted(rows, key=key)


def category(art_type: str, title: str, tags: list[str]) -> str:
    """`music` stays music even when it is ambient; an `ambience` search finds it as well."""
    if art_type.strip().lower() == "music":
        return MUSIC
    marked = words_of(f"{title} {' '.join(tags)}").intersection(AMBIENCE_WORDS)
    return AMBIENCE if marked else EFFECTS


def is_loop(title: str, tags: list[str]) -> bool:
    return bool(words_of(f"{title} {' '.join(tags)}") & LOOP_WORDS)


def licence_marks(licenses: list[str]) -> dict[str, bool]:
    """An entry's licences are a choice, so a mark is set only when none of them is freer."""
    kinds = set()
    for name in licenses:
        words = words_of(name)
        if words & {"gpl", "lgpl", "agpl", "gplv2", "gplv3"}:
            kinds.add("gpl")
        elif "sa" in words:
            kinds.add("sa")
        else:
            kinds.add("free")
    return {
        "shareAlike": "sa" in kinds and "free" not in kinds,
        "gplOnly": kinds == {"gpl"},
    }


def describe(
    asset: dict[str, Any], *, playable: bool, packed: bool, size: str | None, seconds: float | None
) -> dict[str, Any]:
    return {
        "playable": playable,
        "packed": packed,
        "loop": is_loop(asset["title"], asset["tags"]),
        "category": category(asset["artType"], asset["title"], asset["tags"]),
        "size": size,
        "seconds": seconds,
        "licence": licence_marks(asset["licenses"]),
    }
