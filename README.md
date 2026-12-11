# Gamefoundry

Gamefoundry is a standalone, game-agnostic concept research and local AI helper packaged in a single on-demand Docker container. It knows nothing about any specific game.

## What it provides (v1 roadmap)

- **GameArt REST API** (`#2`): multi-modal search across local OpenGameArt / HuggingFace data (`./data/oga.db` and `./data/hf_cache`), returning candidate images, SFX, and audio with license/attribution metadata and file streaming.
- **Local model host proxy** (`#3`): OpenAI-compatible `/v1` proxy to native Ollama or MLX on macOS (`host.docker.internal`) with game-art prompt presets.
- **Iterative Concept Session & Sample export** (`#4`): start from a plain-English concept, refine iteratively, pin/reject references, and export a Sample package ready for image/audio generators (e.g. Nano Banana).
- **Thin Streamable HTTP MCP server** (`#5`): `/mcp` endpoint wrapping the exact same core functions for AI agents.

## Running (on-demand)

```sh
cp .env.example .env
docker compose up --build
curl http://127.0.0.1:8000/health
```

Stop it when you are done designing (`docker compose down`).

## Development & tests

```sh
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
ruff check src tests
pytest -q
```

## Legacy OGA explorer

The previous Docker OGA explorer's 3 local commits are archived on branch `legacy/oga-explorer` and tag `legacy-oga-explorer-2026-12-11`.
