# Production provider evaluation

Issue: [#16](https://github.com/bpaksi/gamefoundry/issues/16)

GameFoundry stays local-first. Existing GameArt search, reference RAG, Concept Lab sample export, and the optional model proxy remain the working production path.

## Current working integrations

| Provider | Role | Cost | Live status |
| --- | --- | --- | --- |
| Local GameArt | Retrieve image/SFX/music references with licenses | $0 | Search works; files are fetched when used |
| Local references | Rulebooks, notes, personal images/audio | $0 | 278 items indexed |
| Local model host | Prompt, critique, research aliases | $0 local | Off unless `MODEL_HOST_URL` is set |
| Concept Lab | Prompt handoff package | $0 | Works with heuristic fallback |

## Proposed unified interface

A later `POST /api/providers/{id}/generate` should accept a `gamefoundry.sample.v1` package plus modality (`image`, `voice`, `sfx`, `music`) and return:

- `providerId`
- `estimatedCost` and `currency`
- `status`: `quoted`, `blocked`, `completed`, `failed`
- `outputs[]` with local paths and attribution
- `approvalRequired: true` for any non-zero cost

Until the owner approves paid calls, `GET /api/providers` reports proposed generators as `available: false`. GameFoundry will not simulate successful paid generations.

## Failure modes

- No model set, or a model that cannot be reached: keep retrieval and heuristic critique.
- Catalog media uncached: return metadata and remote `previewUrls`; do not invent local files.
- Paid provider missing credentials: quote and stop; do not fall through to another vendor silently.
