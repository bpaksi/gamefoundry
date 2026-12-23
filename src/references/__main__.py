from __future__ import annotations

import json

from src.config import load_settings
from src.references.indexer import rebuild_references_index


def main() -> None:
    settings = load_settings()
    summary = rebuild_references_index(settings)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
