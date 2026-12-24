"""The ten beat sounds of #28, with the search as it was and as it is. Reads the catalog only.

Run it where the catalog is, then post what it prints on
https://github.com/bpaksi/gamefoundry/issues/28:

    DATA_DIR=/var/lib/foundry/gamefoundry python -m scripts.beat_sounds
"""

from __future__ import annotations

from src.config import Settings, load_settings
from src.gameart.db import open_readonly_db
from src.gameart.service import build_fts_query, search_assets

# Each is searched the way a beat would ask for it.
BEAT_SOUNDS = (
    ("wind", "ambience"),
    ("fire", "effects"),
    ("crow", "effects"),
    ("bell", "effects"),
    ("marsh", "ambience"),
    ("thunder", "effects"),
    ("crowd", "effects"),
    ("door", "effects"),
    ("footsteps", "effects"),
    ("tavern", "ambience"),
)


def _before(settings: Settings, word: str) -> list[str]:
    """The first five as 0.3.0 gave them, with sounds only."""
    with open_readonly_db(settings.db_path) as conn:
        rows = conn.execute(
            "SELECT a.title, a.art_type FROM assets a JOIN assets_fts ON assets_fts.rowid = a.id "
            "WHERE assets_fts MATCH ? AND LOWER(a.art_type) IN ('music', 'sound effect') "
            "ORDER BY bm25(assets_fts), a.id ASC LIMIT 5",
            (build_fts_query(word),),
        ).fetchall()
    return [f"{row['title']} ({row['art_type']})" for row in rows]


def _after(settings: Settings, word: str, kind: str) -> list[str]:
    found = search_assets(settings, q=word, art_type=kind, limit=5)
    return [f"{item['title']} ({item['artType']})" for item in found["items"]]


def report(settings: Settings) -> str:
    lines: list[str] = []
    for word, kind in BEAT_SOUNDS:
        lines += [f"## {word}", "", "Before, all sounds:", ""]
        lines += [f"{n}. {title}" for n, title in enumerate(_before(settings, word), 1)]
        lines += ["", f"After, {kind}:", ""]
        lines += [f"{n}. {title}" for n, title in enumerate(_after(settings, word, kind), 1)]
        lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    print(report(load_settings()))
