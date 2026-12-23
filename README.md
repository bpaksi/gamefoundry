# Gamefoundry

Gamefoundry is a standalone, game-agnostic concept research, local GameArt search, and local model-host API/MCP server packaged in a single on-demand Docker container.

## Features

- **GameArt multi-modal REST API** (`/api/art/*`): FTS5 search over local OpenGameArt / HuggingFace data (`./data/oga.db` and `./data/hf_cache`), returning mixed images, SFX, and audio with license/attribution credits, facets, and safe local file streaming.
- **Local Reference Library** (`/api/references/*`): FTS5 search and file streaming over user-supplied local reference collections (`./data/references/` indexed into `./data/references.db`) including Markdown notes, CSV tables, PDF rulebooks (page-by-page), images, and audio.
- **Local model-host proxy** (`/v1/*`): OpenAI-compatible proxy to native Ollama or MLX on macOS (`host.docker.internal`) with game-art model aliases (`gameart-prompt`, `gameart-vision`, `gameart-critique`, `gameart-research`), automatic RAG grounding (`use_references: true` / `gameart-research`), autonomous tool-calling (`enable_reference_tools: true`), and graceful offline degradation.
- **Iterative Concept Session & Sample export** (`/api/concepts/*`): start from a plain-English concept, refine across turns with local reference grounding, pin/reject reference assets, and export a `gamefoundry.sample.v1` handoff package (tuned image/audio prompts, pinned references, and attribution credits) ready for downstream asset generators such as Nano Banana.
- **Project-aware creative intelligence** (`/api/projects/*`, `/api/research`): persistent art direction, collections, mood boards, cited research, and critique with heuristic fallback.
- **Health, capabilities, and diagnostics** (`/health`, `/api/capabilities`, `/api/diagnostics`, `/api/providers`): honest availability, recovery steps, and a read-only provider registry.
- **Thin Streamable HTTP MCP server** (`/mcp`): exposes GameArt, Reference Library, Concept Session, and project tools for AI agents (T3 Code, Claude, Antigravity).

## Running on-demand (single container)

```sh
cp .env.example .env
docker compose up -d --build
docker compose exec ollama ollama pull llama3.2
curl http://127.0.0.1:8000/health
```

Ollama runs in Docker by default, so the Mac does not need a native Ollama or MLX install. The model weights stay in the `ollama_models` Docker volume. Docker Desktop on Mac runs that container on CPU, which is slower than native Metal inference.

`GET /health` reports both `gameart` (`ready`, `dbPath`, `assetsCount`) and `modelHost` (`available`, `url`, `models`). Stop the container when you are done designing:

```sh
docker compose down
```

### Data directory

`./data` is mounted into `/data` inside the container:

- `./data/oga.db` — read-only SQLite + FTS5 catalog of OpenGameArt metadata
- `./data/hf_cache` — cached HuggingFace / local asset files (`HF_HOME=/data/hf_cache`)
- `./data/references/<collection>/` — local reference collections (Markdown, CSV, PDF, images, audio)
- `./data/references.db` — SQLite + FTS5 index built from `./data/references/` (auto-built on first query or via `POST /api/references/reindex` / `python -m src.references`)
- `./data/concepts` — persisted Concept Session JSON files (created automatically)

## Optional native Ollama / MLX setup on macOS

The default Compose stack already runs Ollama in Docker. If you later want Apple Silicon GPU acceleration, run a native model host and override `MODEL_HOST_URL` in `.env`:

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

`MODEL_HOST_TIMEOUT` is how many seconds GameFoundry waits for a model-host chat completion. Compose passes it through from `.env` and defaults to `150` so CPU-bound Docker Ollama can finish. Keep it below the client's wait; ArtDesign gives up after 180 seconds. A timeout still returns the heuristic fallback with `fallbackReason` of `Timed out waiting for model host at <url>`.

If Ollama/MLX is stopped, Gamefoundry stays online: `/health` reports `modelHost.available: false` and Concept Session refinement automatically falls back to deterministic keyword search and prompt synthesis.

## REST API endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /health` | Service status, `oga.db` readiness/count, media-cache coverage, `references.db` status, and upstream model-host status |
| `GET /api/capabilities` | Implemented vs proposed capabilities and MCP tool names |
| `GET /api/diagnostics` | Degradation issues, recovery steps, and provider registry |
| `GET /api/providers` | Read-only local/proposed production providers with cost fields |
| `GET /api/art/search?q=&type=&license=&tags=&limit=&offset=` | Multi-modal search returning mixed images, SFX, and audio with `byModality` counts |
| `GET /api/art/assets/{id}` | Full asset metadata, file list, cache status, and formatted attribution credit |
| `GET /api/art/assets/{id}/files/{name}` | Stream a cached image/audio file from `hf_cache` (path-traversal protected) |
| `POST /api/art/assets/{id}/cache` | On-demand cache of one catalog asset's listed files |
| `GET /api/art/facets` | Available asset types, licenses, and top tags with counts |
| `GET /api/references/collections` | List indexed local reference collections with file and modality counts |
| `GET /api/references/search?q=&collection=&modality=&limit=&offset=` | FTS5 search over local reference docs, CSVs, PDFs, images, and audio with snippets |
| `GET /api/references/items/{id}?maxChars=&offsetChars=` | Reference item metadata, section/page outline, and windowed text content |
| `GET /api/references/lookup?path=&maxChars=&offsetChars=` | Same reference payload keyed by relative path |
| `GET /api/references/files/{path}` | Stream a local reference file (image, audio, PDF, markdown, CSV; path-traversal protected) |
| `POST /api/references/reindex` | Rebuild `references.db` from `./data/references/` |
| `GET /v1/models` | Upstream models plus Gamefoundry aliases (`gameart-prompt`, `gameart-vision`, `gameart-critique`, `gameart-research`) |
| `POST /v1/chat/completions` | OpenAI-compatible proxy supporting RAG grounding (`model: "gameart-research"` or `use_references: true`) and autonomous local-reference tool calling (`enable_reference_tools: true`) |
| `POST /api/concepts` | Start a Concept Session from a plain-English description |
| `GET /api/concepts` / `GET /api/concepts/{id}` | List or inspect saved Concept Sessions |
| `POST /api/concepts/{id}/refine` | Apply a plain-English refinement turn and refresh candidates |
| `POST /api/concepts/{id}/references` | Pin, reject, unpin, or unreject candidate assets |
| `GET /api/concepts/{id}/sample` | Export `gamefoundry.sample.v1` handoff JSON (prompts, refs, credits) |
| `GET/POST /api/projects` | List or create persistent game-agnostic projects |
| `PUT /api/projects/{id}/art-direction` | Persistent palette, style, character, and environment consistency |
| `POST /api/projects/{id}/collections` / `moodboards` | Project reference collections and mood boards |
| `POST /api/projects/{id}/critique` | Cited critique with heuristic fallback |
| `POST /api/research` | Cited search across local references and GameArt |
| `POST /mcp` | Streamable HTTP MCP server endpoint |

The ArtDesign integration contract lives in [`docs/INTEGRATION_CONTRACT.md`](docs/INTEGRATION_CONTRACT.md) and is tracked in GitHub issue #12.

## MCP server (`/mcp`)

Gamefoundry exposes a Streamable HTTP MCP server at `http://127.0.0.1:8000/mcp` with typed tools:

- `search_art` — multi-modal GameArt search (`q`, `type`, `license`, `tags`, `limit`, `offset`)
- `get_asset` — asset metadata, cache status, and attribution credit (`asset_id`)
- `list_facets` — available types, licenses, and top tags (`top_tags_limit`)
- `start_concept` — start a Concept Session (`prompt`, `limit`, `license`, `type`)
- `refine_concept` — refine an existing Concept Session (`session_id`, `feedback`, `limit`)
- `pin_reference` — pin/reject/unpin/unreject references (`session_id`, `asset_id`, `action` or bulk lists)
- `export_sample` — export a `gamefoundry.sample.v1` handoff package (`session_id`)
- `list_reference_collections` — list local reference collections and counts by modality
- `search_references` — full-text and media search over local references (`q`, `collection`, `modality`, `limit`, `offset`)
- `get_reference` — read metadata, section outline, and windowed text of a local reference (`ref_id` or `path`, `max_chars`, `offset_chars`)
- `list_projects` / `create_project` / `get_project` — persistent project memory
- `update_art_direction` — palette, style, character, and environment consistency
- `research` — cited search across references and GameArt
- `critique_project` — project-aware critique with heuristic fallback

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
