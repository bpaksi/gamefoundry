# GameFoundry integration contract

Version: `0.4.0`  
Canonical tracking issue: [#12](https://github.com/bpaksi/gamefoundry/issues/12)  
Base URL: `http://127.0.0.1:8000`

This contract is for ArtDesign (`bpaksi/bloodtower`) and other consumers. Existing prefixes stay compatible: `/health`, `/api/art/*`, `/api/concepts/*`, `/v1/*`, `/mcp`. New fields are additive.

## Availability states

`GET /health` always returns HTTP 200 while the process is up.

| Field | Meaning |
| --- | --- |
| `ok` | Process is serving. Kept for existing consumers. |
| `status` | `ready`, `degraded`, or `unavailable`. |
| `gameart.ready` | `oga.db` is readable. |
| `gameart.mediaCache.ready` | At least one local catalog image/audio file is cached. |
| `references.ready` | `references.db` is readable. |
| `modelHost.configured` | A model is set. `false` is the normal state. |
| `modelHost.available` | The model that is set answered. |

- `unavailable`: the catalog is missing.
- `degraded`: something that was set up is not working. Today that is a model that is set and does not answer.
- `ready`: everything else. **Changed in 0.4.0:** an empty media cache, a missing reference library and having no model used to make it `degraded`. They are normal, so read each part's own `ready` or `available` instead.

With no model set, `modelHost` is `{"available": false, "configured": false, "url": null, "models": [], "reason": "No model is set"}`. Concept Lab and critique use their built-in rules whenever there is no model or it does not answer.

## Implemented endpoints

### Health and discovery

| Method | Path | Notes |
| --- | --- | --- |
| `GET` | `/health` | Compatible payload plus additive `status`, `version`, `gameart.mediaCache`, `references.stale`. |
| `GET` | `/api/capabilities` | Implemented vs proposed capabilities and MCP tool names. |
| `GET` | `/api/diagnostics` | Issues, recovery steps, provider registry. |
| `GET` | `/api/providers` | Read-only provider list with cost fields. Paid providers are never called. |

Example `GET /health` with no model set:

```json
{
  "ok": true,
  "status": "ready",
  "service": "gamefoundry",
  "version": "0.4.0",
  "gameart": {
    "ready": true,
    "dbPath": "/data/oga.db",
    "assetsCount": 33914,
    "mediaCache": {
      "ready": false,
      "cachedMediaFiles": 0,
      "remotePreviewFallback": true
    }
  },
  "references": {
    "ready": true,
    "itemsCount": 278,
    "chunksCount": 592,
    "collectionsCount": 3,
    "stale": false
  },
  "modelHost": {
    "available": false,
    "configured": false,
    "url": null,
    "models": [],
    "reason": "No model is set"
  },
  "museums": {
    "artic": {
      "name": "Art Institute of Chicago",
      "available": null,
      "checkedAt": null,
      "reason": "Not asked yet"
    }
  },
  "mouthMap": {"available": true, "rhubarb": "1.14.0"}
}
```

### GameArt (`/api/art/*`) — implemented, compatible

| Method | Path | Notes |
| --- | --- | --- |
| `GET` | `/api/art/search?q=&type=&license=&tags=&limit=&offset=` | Mixed modalities, attribution, `previewUrls`, `cacheStatus`. |
| `GET` | `/api/art/assets/{id}` | Full metadata and credit line. |
| `GET` | `/api/art/assets/{id}/files/{name}` | Streams a **locally cached** file. Uncached files return **404**. |
| `GET` | `/api/art/assets/{id}/files/{name}?fetch=true` | Plays one sound, downloading that file alone the first time. Supports `Range`, so a player can seek. |
| `GET` | `/api/art/assets/{id}/files/{zip}?member={path}&fetch=true` | Plays one sound from inside a zip. |
| `GET` | `/api/art/assets/{id}/sounds?open={zip}` | Every sound of an asset. `open` is optional and downloads that zip to list what is in it. |
| `POST` | `/api/art/assets/{id}/cache` | On-demand download of that asset's catalog files only. Also runs when pinning or exporting. |
| `GET` | `/api/art/facets` | Types, licenses, top tags. |

Searching for sounds ([#28](https://github.com/bpaksi/gamefoundry/issues/28)):

| `type` | Gives |
| --- | --- |
| `effects` | Sound effects that are not an ambience |
| `ambience` | Effects and music marked as an ambience by a tag or the title |
| `music` | Music. A track marked as an ambience is under both |
| `audio`, `sfx` | As before: every sound, and every sound effect |

- When every `type` asked for is a sound, entries with every word come first. Then a word in the title beats one in a tag, which beats one in the description, a neighbour (swamp for marsh), and the start of a longer word (crowd for crow). Effects come before music when they match equally well.
- `effects` and `ambience` also find a word's singular or plural and its neighbours. **`audio`, `sfx` and `music` give the same entries as in 0.3.0, in the new order.**
- A search with no `type`, or with any type that is not a sound, keeps its entries and its order.

Every result whose `modality` is `sfx` or `audio` has a `sound`:

```json
{
  "playable": true,
  "packed": false,
  "loop": true,
  "category": "ambience",
  "size": "2.4 Mb",
  "seconds": null,
  "licence": {"shareAlike": false, "gplOnly": false}
}
```

- `playable` means a sound file is here or can be fetched. `size` and `seconds` are for the first one. `seconds` is known only once that file is here.
- `packed` means its sounds, if any, are inside a zip. List them with `/sounds?open=`.
- `loop` means it is tagged or titled as one. `category` is `effects`, `ambience` or `music`.
- Licences are alternatives, so a mark is set only when no freer one is offered. `gplOnly` is every licence a GPL. `shareAlike` is a share-alike licence with nothing freer beside it. `CC0, GPL 3.0` is neither.

Sounds ([#27](https://github.com/bpaksi/gamefoundry/issues/27)):

```json
{
  "assetId": 2,
  "sounds": [
    {
      "name": "wind/low.ogg",
      "archive": "ambience.zip",
      "size": "212.4 Kb",
      "mediaType": "audio/ogg",
      "cached": true,
      "seconds": 31.5,
      "streamUrl": "/api/art/assets/2/files/ambience.zip?member=wind%2Flow.ogg&fetch=true"
    }
  ],
  "archives": [{"name": "ambience.zip", "size": "4.1 Mb", "state": "open", "reason": null}]
}
```

- `seconds` is `null` until that sound has been played once, or when its length cannot be read.
- A first play answers only when the whole file is here. A 15.7 MB recording took 30 seconds on 2026-12-24, so show the wait for a large `size`.
- An archive's `state` is `closed` (not downloaded, ask with `open`), `open`, `unreadable` or `unsupported`. Only zips can be opened.
- Only sounds can be fetched this way, only from OpenGameArt, and only up to 64 MB each, packed or unpacked.
- `413` is too large, `415` not a sound or not a zip, `422` a damaged or locked zip, `502` the site did not give the file, `503` downloads are turned off. Each has a `detail` to show.

Uncached file error:

```json
{"detail": "File '10_basic_message_boxes_by_CharlesGabriel.png' for asset 1 is not cached locally"}
```

Consumers should render `previewUrls` when `cacheStatus.cachedFilesCount` is 0. GameFoundry does **not** download the full corpus. It caches files only for pinned, exported, or explicitly requested assets ([#18](https://github.com/bpaksi/gamefoundry/issues/18)).

### Museums (`/api/museums/*`)

Public-domain works from museums with an open API and no key ([#23](https://github.com/bpaksi/gamefoundry/issues/23)). Today that is the Art Institute of Chicago, `artic`.

| Method | Path | Notes |
| --- | --- | --- |
| `GET` | `/api/museums/search?q=&limit=&offset=` | Works from every museum. `limit` (at most 50) and `offset` are for each museum. |
| `GET` | `/api/museums/{museum}/works/{id}` | One work, in the same shape. 404 when there is none, or it is not public domain with a picture. 502 when the museum fails. |

```json
{
  "query": "storm at sea",
  "total": 1000,
  "limit": 1,
  "offset": 0,
  "hasMore": true,
  "items": [
    {
      "id": "110507",
      "museum": "artic",
      "title": "In the Sea",
      "artist": "Arnold Böcklin",
      "date": "1883",
      "credit": "Art Institute of Chicago, Joseph Winterbotham Collection",
      "artType": "Painting",
      "modality": "image",
      "author": "Arnold Böcklin",
      "description": "",
      "url": "https://www.artic.edu/artworks/110507",
      "sourceRepo": "artic",
      "tags": [],
      "licenses": ["CC0"],
      "attribution": {"creditLine": "…"},
      "previewUrls": ["https://www.artic.edu/iiif/2/fa81bfb9-5a07-5e3c-33b4-4efde68981c8/full/843,/0/default.jpg"],
      "pictureUrl": "https://www.artic.edu/iiif/2/fa81bfb9-5a07-5e3c-33b4-4efde68981c8/full/843,/0/default.jpg",
      "files": [],
      "workUrl": "/api/museums/artic/works/110507"
    }
  ],
  "errors": []
}
```

- `total` is what can be paged to. The Art Institute gives nothing past its 1,000th result, so `total` stops there.
- `id` is a string and belongs to its `museum`, so keep both.
- `pictureUrl` is the picture at 843 px wide, on the museum's own site. `previewUrls` holds the same address, and `files` is always empty: GameFoundry keeps no copy.
- Works with no picture, or not marked public domain by the museum, are never returned. `description` is always empty, since the museum licenses its texts CC-BY.
- A museum that fails is in `errors` as `{"museum": "artic", "reason": "…"}`, and the others still answer. The search itself is still 200.
- The museum gets the search words, the paging, the names of the fields and the two filters (public domain, has a picture), and nothing else.
- `/health` has `museums`: for each one `available`, `checkedAt`, and a `reason` when it is not available, from its last answer. Before the first search `available` is `null`. It never asks the museum, and never changes `status`.

### Mouth map (`POST /api/mouth-map`)

When each mouth shape shows in a recorded line, worked out by [Rhubarb Lip Sync](https://github.com/DanielSWolf/rhubarb-lip-sync) on the machine GameFoundry runs on ([#30](https://github.com/bpaksi/gamefoundry/issues/30)).

**The request** is the recording itself as the body, not a form.

- `Content-Type` is `audio/wav`, `audio/ogg` or `audio/mp4` (for an M4A).
- `Mouth-Map-Words` is optional: the words that are spoken, as percent-encoded UTF-8, up to 2,000 characters. They make the map better. They go in a header so a script never lands in an access log.

```sh
curl -H 'Content-Type: audio/wav' -H 'Mouth-Map-Words: The%20road%20is%20closed.' \
  --data-binary @line.wav http://127.0.0.1:8000/api/mouth-map
```

```json
{
  "shapes": [
    {"shape": "X", "start": 0.0, "end": 0.45},
    {"shape": "F", "start": 0.45, "end": 0.72}
  ],
  "seconds": 0.72,
  "sha256": "…",
  "rhubarb": "1.14.0"
}
```

- `shapes` are in order, touch each other and cover the whole recording. `X` is a closed mouth at rest, and `A` to `H` are Rhubarb's eight speaking shapes.
- `sha256` is of the recording as it was sent, so a map can be matched to its take.
- **Wait longer than 180 seconds for the answer.** A 3 second line takes about 5 seconds, and one of 60 seconds nearly 2 minutes.
- An OGG, or a WAV that gives its length as unknown, cannot be told from a short one when it was cut off. Compare `seconds` with the length you expect.
- Nothing is kept: the recording is deleted after the answer, whatever it is. Hanging up stops the work.

| HTTP | When |
| --- | --- |
| 400 | No recording, or words that are too long or not encoded |
| 408 | The recording took longer than 60 seconds to arrive |
| 413 | Larger than 20 MB |
| 415 | Another `Content-Type` |
| 422 | Damaged, silent, or longer than 60 seconds |
| 429 | Another map is being made. One is made at a time, so try again |
| 502 | Rhubarb failed on it |
| 503 | Mouth maps are off |
| 504 | It took longer than 180 seconds |

Each has a `detail` to show. `/health` has `mouthMap`: `{"available": true, "rhubarb": "1.14.0"}`, or `available: false` with a `reason`. It never changes `status`.

### References (`/api/references/*`) — implemented

| Method | Path | Notes |
| --- | --- | --- |
| `GET` | `/api/references/collections` | Collection counts by modality. |
| `GET` | `/api/references/search?q=&collection=&modality=&limit=&offset=` | FTS5 snippets. |
| `GET` | `/api/references/items/{id}?maxChars=&offsetChars=` | Windowed text. |
| `GET` | `/api/references/lookup?path=&maxChars=&offsetChars=` | Same payload, keyed by relative path. |
| `GET` | `/api/references/files/{path}` | Stream a local reference file. Path traversal returns 400. |
| `POST` | `/api/references/reindex` | Rebuild `references.db`. |

### Concept Lab (`/api/concepts/*`) — implemented, compatible

| Method | Path | Notes |
| --- | --- | --- |
| `POST` | `/api/concepts` | 201 session. Additive `referenceMatches`. |
| `GET` | `/api/concepts` / `GET /api/concepts/{id}` | List or inspect. |
| `POST` | `/api/concepts/{id}/refine` | Refinement turn. |
| `POST` | `/api/concepts/{id}/references` | Pin/reject. |
| `GET` | `/api/concepts/{id}/sample` | `gamefoundry.sample.v1`. Additive `localReferences`. |

With no model, or one that does not answer, `modelUsed` is `false` and `fallbackReason` explains the heuristic brief.

GameFoundry waits `MODEL_HOST_TIMEOUT` seconds for each model-host chat completion. It is `30` when that variable is not set. A timeout still returns HTTP 200 with `modelUsed: false` and `fallbackReason` of `Timed out waiting for model host at <url>`. Clients should wait longer than this limit so GameFoundry's fallback answer can arrive; ArtDesign waits 180 seconds, so keep `MODEL_HOST_TIMEOUT` below 180.

### Model host (`/v1/*`) — implemented, compatible

| Method | Path | Notes |
| --- | --- | --- |
| `GET` | `/v1/models` | Upstream models plus aliases, including `gameart-research`. No model, or offline: 503 OpenAI-style error. |
| `POST` | `/v1/chat/completions` | Proxy. Additive `use_references`, `reference_collection`, `reference_limit`, `enable_reference_tools`. Successful grounded responses may include `gamefoundry_references`. |

With no model set, both answer this. A model that is set and cannot be reached gives `model_host_offline` instead.

```json
{
  "error": {
    "message": "No model is set",
    "type": "model_host_unavailable",
    "code": "model_host_not_set"
  }
}
```

### Projects and research — implemented in 0.2.0

| Method | Path | Notes |
| --- | --- | --- |
| `GET`/`POST` | `/api/projects` | List or create a game-agnostic project. |
| `GET`/`PATCH` | `/api/projects/{id}` | Inspect or rename. |
| `PUT` | `/api/projects/{id}/art-direction` | Persistent palette, style, character/environment consistency. |
| `POST` | `/api/projects/{id}/collections` | Named reference/asset collections. |
| `POST` | `/api/projects/{id}/moodboards` | Mood boards of reference or GameArt ids. |
| `POST` | `/api/projects/{id}/critique` | Cited critique; heuristic fallback if the model host is offline or times out. |
| `POST` | `/api/research` | Cited search across references and GameArt. |

### MCP (`/mcp`) — implemented, compatible

`POST /mcp` Streamable HTTP JSON-RPC. Protocol versions `2025-03-26` and `2024-11-05`.

Existing tools remain: `search_art`, `get_asset`, `list_facets`, `start_concept`, `refine_concept`, `pin_reference`, `export_sample`, `list_reference_collections`, `search_references`, `get_reference`.

Additive tools: `list_projects`, `create_project`, `get_project`, `update_art_direction`, `research`, `critique_project`.

Registration:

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

## Error handling

| Condition | HTTP | Shape |
| --- | --- | --- |
| Validation | 400 | FastAPI `{"detail": ...}` |
| Missing asset/session/project/reference | 404 | `{"detail": ...}` |
| Catalog or references unavailable | 503 | `{"detail": ...}` |
| No model set, on `/v1/*` | 503 | OpenAI `error` with `code: "model_host_not_set"` |
| Model host offline on `/v1/*` | 503 | OpenAI `error` with `code: "model_host_offline"` |
| Model host timeout on `/v1/*` | 503 | OpenAI `error` with `code: "model_host_timeout"` and message `Timed out waiting for model host at <url>` |
| Model host timeout on concept or critique | 200 | `modelUsed: false`, `fallbackReason: "Timed out waiting for model host at <url>"` |
| Uncached catalog file | 404 | `{"detail": "... not cached locally"}` |
| MCP tool/domain error | 200 JSON-RPC | `result.isError: true` |

## Proposed, not implemented

These are listed so ArtDesign does not depend on them yet:

- `POST /api/providers/{id}/generate` paid image/voice/sfx/music generation ([#16](https://github.com/bpaksi/gamefoundry/issues/16))

## Version compatibility

- `0.1.0` consumers of `/health`, `/api/art/*`, `/api/concepts/*`, `/v1/*`, and `/mcp` continue to work.
- `0.2.0` adds fields and endpoints; it does not remove or rename existing ones.
- `0.3.0` adds playing and listing sounds; it does not remove or rename existing ones.
- `0.4.0` makes no model the normal state, and changes what `degraded` means (see Availability states). It adds museums, mouth maps, the `effects` and `ambience` types and `sound` on each result, and puts sound-only searches in a new order. It does not remove or rename a field.
- Sample export schema remains `gamefoundry.sample.v1`.
