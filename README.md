# Gamefoundry

Gamefoundry is a standalone, game-agnostic concept research, local GameArt search, and local model-host API/MCP server packaged in a single on-demand Docker container.

## Features

- **GameArt multi-modal REST API** (`/api/art/*`): FTS5 search over local OpenGameArt / HuggingFace data (`./data/oga.db` and `./data/hf_cache`), returning mixed images, SFX, and audio with license/attribution credits, facets, and safe local file streaming.
- **Local model-host proxy** (`/v1/*`): OpenAI-compatible proxy to native Ollama or MLX on macOS (`host.docker.internal`) with game-art model aliases (`gameart-prompt`, `gameart-vision`, `gameart-critique`) and graceful offline degradation.
- **Iterative Concept Session & Sample export** (`/api/concepts/*`): start from a plain-English concept, refine across turns, pin/reject reference assets, and export a `gamefoundry.sample.v1` handoff package (tuned image/audio prompts, pinned references, and attribution credits) ready for downstream asset generators such as Nano Banana.
- **Thin Streamable HTTP MCP server** (`/mcp`): exposes the exact same GameArt and Concept Session core functions as 7 typed MCP tools for AI agents (T3 Code, Claude, Antigravity).

## Running on-demand (single container)

```sh
cp .env.example .env
docker compose up -d --build
curl http://127.0.0.1:8000/health
```

`GET /health` reports both `gameart` (`ready`, `dbPath`, `assetsCount`) and `modelHost` (`available`, `url`, `models`). Stop the container when you are done designing:

```sh
docker compose down
```

### Data directory

`./data` is mounted into `/data` inside the container:

- `./data/oga.db` — read-only SQLite + FTS5 catalog of OpenGameArt metadata
- `./data/hf_cache` — cached HuggingFace / local asset files (`HF_HOME=/data/hf_cache`)
- `./data/concepts` — persisted Concept Session JSON files (created automatically)

## Native Ollama / MLX setup on macOS

Run your local model host natively on macOS so it uses Apple Silicon GPU acceleration, and point the container at it via `MODEL_HOST_URL` in `.env`:

- **Ollama** (default port `11434`):
  ```dotenv
  MODEL_HOST_URL=http://host.docker.internal:11434/v1
  ```
- **MLX (`mlx_lm.server` / MLX OpenAI server)** (e.g. port `8080`):
  ```dotenv
  MODEL_HOST_URL=http://host.docker.internal:8080/v1
  ```

Optional model-alias overrides in `.env`:

```dotenv
GAMEART_PROMPT_MODEL=llama3.2
GAMEART_VISION_MODEL=llama3.2-vision
GAMEART_CRITIQUE_MODEL=llama3.2
# Optional JSON map for custom aliases/system prompts:
# GAMEFOUNDRY_MODEL_ALIASES={"gameart-prompt":{"upstream_model":"qwen2.5:14b"}}
```

If Ollama/MLX is stopped, Gamefoundry stays online: `/health` reports `modelHost.available: false` and Concept Session refinement automatically falls back to deterministic keyword search and prompt synthesis.

## REST API endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /health` | Service status, `oga.db` readiness/count, and upstream model-host status |
| `GET /api/art/search?q=&type=&license=&tags=&limit=&offset=` | Multi-modal search returning mixed images, SFX, and audio with `byModality` counts |
| `GET /api/art/assets/{id}` | Full asset metadata, file list, cache status, and formatted attribution credit |
| `GET /api/art/assets/{id}/files/{name}` | Stream a cached image/audio file from `hf_cache` (path-traversal protected) |
| `GET /api/art/facets` | Available asset types, licenses, and top tags with counts |
| `GET /v1/models` | Upstream models plus Gamefoundry game-art aliases |
| `POST /v1/chat/completions` | OpenAI-compatible chat completions proxy (streaming + non-streaming) |
| `POST /api/concepts` | Start a Concept Session from a plain-English description |
| `GET /api/concepts` / `GET /api/concepts/{id}` | List or inspect saved Concept Sessions |
| `POST /api/concepts/{id}/refine` | Apply a plain-English refinement turn and refresh candidates |
| `POST /api/concepts/{id}/references` | Pin, reject, unpin, or unreject candidate assets |
| `GET /api/concepts/{id}/sample` | Export `gamefoundry.sample.v1` handoff JSON (prompts, refs, credits) |
| `POST /mcp` | Streamable HTTP MCP server endpoint |

## MCP server (`/mcp`)

Gamefoundry exposes a Streamable HTTP MCP server at `http://127.0.0.1:8000/mcp` with 7 typed tools:

- `search_art` — multi-modal GameArt search (`q`, `type`, `license`, `tags`, `limit`, `offset`)
- `get_asset` — asset metadata, cache status, and attribution credit (`asset_id`)
- `list_facets` — available types, licenses, and top tags (`top_tags_limit`)
- `start_concept` — start a Concept Session (`prompt`, `limit`, `license`, `type`)
- `refine_concept` — refine an existing Concept Session (`session_id`, `feedback`, `limit`)
- `pin_reference` — pin/reject/unpin/unreject references (`session_id`, `asset_id`, `action` or bulk lists)
- `export_sample` — export a `gamefoundry.sample.v1` handoff package (`session_id`)

### Registering `/mcp` in AI clients

**T3 Code / Antigravity / generic Streamable HTTP MCP config:**

```json
{
  "mcpServers": {
    "gamefoundry": {
      "type": "streamable-http",
      "url": "http://127.0.0.1:8000/mcp"
    }
  }
}
```

**Claude Code CLI:**

```sh
claude mcp add --transport http gamefoundry http://127.0.0.1:8000/mcp
```

## Development & tests

Using a local Python 3.12+ virtualenv:

```sh
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
ruff check src tests
pytest -q
```

Or using the built Docker image:

```sh
docker compose build
docker run --rm -v "$(pwd):/app" -w /app gamefoundry-gamefoundry:latest ruff check src tests
docker run --rm -v "$(pwd):/app" -w /app gamefoundry-gamefoundry:latest pytest -q
```

## Legacy OGA explorer

The previous Docker OGA explorer's 3 local commits are archived on branch `legacy/oga-explorer` and tag `legacy-oga-explorer-2026-12-11`.
