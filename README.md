# Gamefoundry

Gamefoundry is a standalone, game-agnostic service: open art, sound and museum search, a local reference library, mouth maps for recorded lines, and concept research, over a plain API and MCP. It has no AI of its own and needs none.

## Features

- **GameArt multi-modal REST API** (`/api/art/*`): FTS5 search over local OpenGameArt / HuggingFace data (`./data/oga.db` and `./data/hf_cache`), returning mixed images, SFX, and audio with license/attribution credits, facets, and safe local file streaming.
- **Museum search** (`/api/museums/*`): works the Art Institute of Chicago marks public domain, in the same shape as open art. Only the search words are sent.
- **Mouth maps** (`POST /api/mouth-map`): when each mouth shape shows in a recorded line, from [Rhubarb Lip Sync](https://github.com/DanielSWolf/rhubarb-lip-sync) 1.14.0 (MIT). Optional: without Rhubarb everything else works.
- **Local Reference Library** (`/api/references/*`): FTS5 search and file streaming over user-supplied local reference collections (`./data/references/` indexed into `./data/references.db`) including Markdown notes, CSV tables, PDF rulebooks (page-by-page), images, and audio.
- **Optional model proxy** (`/v1/*`): with `MODEL_HOST_URL` set, an OpenAI-compatible proxy with game-art model aliases (`gameart-prompt`, `gameart-vision`, `gameart-critique`, `gameart-research`), automatic RAG grounding (`use_references: true` / `gameart-research`) and tool-calling (`enable_reference_tools: true`). With none set, which is normal, it says so and everything else works.
- **Iterative Concept Session & Sample export** (`/api/concepts/*`): start from a plain-English concept, refine across turns with local reference grounding, pin/reject reference assets, and export a `gamefoundry.sample.v1` handoff package (tuned image/audio prompts, pinned references, and attribution credits) ready for downstream asset generators such as Nano Banana.
- **Project-aware creative intelligence** (`/api/projects/*`, `/api/research`): persistent art direction, collections, mood boards, cited research, and critique with heuristic fallback.
- **Health, capabilities, and diagnostics** (`/health`, `/api/capabilities`, `/api/diagnostics`, `/api/providers`): honest availability, recovery steps, and a read-only provider registry.
- **Thin Streamable HTTP MCP server** (`/mcp`): exposes GameArt, Reference Library, Concept Session, and project tools for AI agents (T3 Code, Claude, Antigravity).

## Running it

It needs Python 3.12 and nothing else.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
GAMEFOUNDRY_ONDEMAND_CACHE=true DATA_DIR=./data uvicorn src.main:app --host 127.0.0.1 --port 8000
curl http://127.0.0.1:8000/health
```

`GET /health` says `ready` once the catalog, `oga.db`, is in the data folder. It is a copied file: nothing here makes one. An empty media cache, no reference library and no model are all normal, and each has its own entry. It has no login, so keep it on `127.0.0.1`.

**On Hammer** it runs as the `foundry-gamefoundry` service, under its own user, with its data in `/var/lib/foundry/gamefoundry`. [`gamefoundry-install` in bpaksi/foundry](https://github.com/bpaksi/foundry/pull/102) installs and updates it.

### Settings

Settings are environment variables. Set them in the shell or in the service file.

| Variable | What it does |
| --- | --- |
| `DATA_DIR` | Where the data is. `/data` when it isn't set |
| `HF_HOME` | Where fetched media is kept. `hf_cache` in the data folder when it isn't set |
| `GAMEFOUNDRY_ONDEMAND_CACHE` | `true` lets it fetch a file from OpenGameArt when one is played, pinned or exported |
| `RHUBARB_PATH` | The `rhubarb` program, with its `res` folder beside it. Left out, mouth maps are off |
| `MODEL_HOST_URL` | An OpenAI-compatible model, such as `http://127.0.0.1:8080/v1`. Left out, there is no model |
| `MODEL_HOST_TIMEOUT` | How long to wait for that model, in seconds. 30 when it isn't set. ArtDesign gives up after 180 |
| `GAMEART_PROMPT_MODEL`, `GAMEART_VISION_MODEL`, `GAMEART_CRITIQUE_MODEL` | Which model each alias uses |
| `GAMEFOUNDRY_MODEL_ALIASES` | A JSON map of further aliases and their system prompts |

With no model, or one that is stopped, concepts and critiques use their built-in rules and `fallbackReason` says why.

### Data folder

- `oga.db`: read-only SQLite + FTS5 catalog of OpenGameArt metadata
- `hf_cache/`: fetched media files
- `references/<collection>/`: your own reference collections (Markdown, CSV, PDF, images, audio)
- `references.db`: the index built from `references/` (made on the first query, or with `POST /api/references/reindex` or `python -m src.references`)
- `concepts/`, `projects/`: saved sessions and projects (made automatically)

## REST API endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /health` | Service status, `oga.db` readiness/count, media-cache coverage, `references.db` status, and model status |
| `GET /api/capabilities` | Implemented vs proposed capabilities and MCP tool names |
| `GET /api/diagnostics` | Degradation issues, recovery steps, and provider registry |
| `GET /api/providers` | Read-only local/proposed production providers with cost fields |
| `GET /api/art/search?q=&type=&license=&tags=&limit=&offset=` | Multi-modal search returning mixed images, SFX, and audio with `byModality` counts. `type` can be `effects`, `ambience` or `music` for sounds |
| `GET /api/art/assets/{id}` | Full asset metadata, file list, cache status, and formatted attribution credit |
| `GET /api/art/assets/{id}/files/{name}` | Stream a cached image/audio file from `hf_cache` (path-traversal protected) |
| `POST /api/art/assets/{id}/cache` | On-demand cache of one catalog asset's listed files |
| `GET /api/art/facets` | Available asset types, licenses, and top tags with counts |
| `GET /api/museums/search?q=&limit=&offset=` | Public-domain works from the Art Institute of Chicago |
| `GET /api/museums/{museum}/works/{id}` | One museum work and its picture |
| `POST /api/mouth-map` | The mouth shapes of a WAV, OGG or M4A recording. Needs Rhubarb |
| `GET /api/references/collections` | List indexed local reference collections with file and modality counts |
| `GET /api/references/search?q=&collection=&modality=&limit=&offset=` | FTS5 search over local reference docs, CSVs, PDFs, images, and audio with snippets |
| `GET /api/references/items/{id}?maxChars=&offsetChars=` | Reference item metadata, section/page outline, and windowed text content |
| `GET /api/references/lookup?path=&maxChars=&offsetChars=` | Same reference payload keyed by relative path |
| `GET /api/references/files/{path}` | Stream a local reference file (image, audio, PDF, markdown, CSV; path-traversal protected) |
| `POST /api/references/reindex` | Rebuild `references.db` from `./data/references/` |
| `GET /v1/models` | Needs a model. Upstream models plus Gamefoundry aliases (`gameart-prompt`, `gameart-vision`, `gameart-critique`, `gameart-research`) |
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

## Legacy OGA explorer

The previous OGA explorer's 3 local commits are archived on branch `legacy/oga-explorer` and tag `legacy-oga-explorer-2026-12-11`.
