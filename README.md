# gamefoundry

A local-first, Dockerized pre-production workbench for indie game developers, styled with the **Quartz** design system (`@ui-sdk/react` + `@ui-sdk/core` + Next.js 16 + Tailwind v4).

`gamefoundry` puts your **game project (and packs)** at the center: track which assets still need to be created, verify which files already exist on disk, search a local **OpenGameArt.org** catalog with inline audio previews, and assemble zero-extra-cost **Prompt + Reference Packs** (for Gemini Pro / Nano Banana or any AI generator) before handing finalized specs off to `asset-studio`.

## Features

- **Project- & Pack-Driven Focus**: Supports both multi-pack games (e.g., `packs/base`, `packs/dracula` with `pack.yaml` + `cast.yaml`) and single-pack games, with live on-disk file existence checks.
- **Isolated in Docker**: All Python, Node, Hugging Face caches, and SQLite metadata stay inside the container and its `./data` volume.
- **OpenGameArt Metadata Indexer**: Auto-discovers `nyuuzyou/OpenGameArt-*` datasets on Hugging Face, downloads metadata only (skipping multi-GB asset ZIPs), and builds a fast **SQLite + FTS5** search index.
- **Repo-Native Project Context**: Stores each game's Style Bible in `<game-repo>/.gamefoundry/project.yaml` and custom tracked assets in `<game-repo>/.gamefoundry/assets/<pack>.yaml`.
- **Zero-Cost Prompt + Reference Packs**: Combines your Style Bible + pinned OpenGameArt references into copy-ready prompts and `asset-job.json` snippets.

## Quick Start

Use the included `./gamefoundry` management script:

```bash
# 1. Configure your projects parent folder and port (interactive or one-liner)
./gamefoundry setup
# or:
./gamefoundry config projects /path/to/your/game-repos

# 2. Build and start the container
./gamefoundry rebuild

# 3. Index OpenGameArt metadata into SQLite (or click "Sync OGA Index" in the UI)
./gamefoundry index

# 4. Open the Web UI (http://localhost:8000)
./gamefoundry open
```

### All `./gamefoundry` Commands

```bash
./gamefoundry start | stop | restart | rebuild | status | logs | open
./gamefoundry setup
./gamefoundry config show
./gamefoundry config projects <dir>
./gamefoundry config port <port>
./gamefoundry config hf-token <token|clear>
./gamefoundry index
./gamefoundry test
```

## License

MIT
