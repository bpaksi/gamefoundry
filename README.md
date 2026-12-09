# gamefoundry

A local-first, Dockerized pre-production workbench for indie game developers.

`gamefoundry` helps you discover open-licensed game assets from **OpenGameArt.org**, maintain a repo-native **Style Bible / Project Context**, and assemble zero-extra-cost **Prompt + Reference Packs** (for Gemini Pro / Nano Banana or any AI generator) before handing finalized specs off to a production pipeline like `asset-studio`.

## Features (Phase 1)

- **Isolated in Docker**: All Python dependencies, Hugging Face caches, and metadata indexes stay inside the container and its `./data` volume.
- **OpenGameArt Metadata Indexer**: Automatically discovers `nyuuzyou/OpenGameArt-*` datasets on Hugging Face, downloads metadata only (skipping multi-GB asset ZIPs), and builds a fast **SQLite + FTS5** search index.
- **Catalog Explorer Web UI**: Filter by keyword, `art_type` (Sound Effect, 2D Art, Music, Texture, 3D Art, etc.), and `license` (CC0, CC-BY, OGA-BY, etc.) with live catalog stats.
- **Repo-Native Project Context**: Mount your parent folder of game repositories (`PROJECTS_DIR`), switch projects in the UI, and store each game's Style Bible in `<game-repo>/.gamefoundry/project.yaml`.
- **Prompt + Reference Pack Builder**: Combine your project's Style Bible + pinned OpenGameArt references into copy-ready prompts for Gemini Pro / Nano Banana and `asset-job.json` snippets.

## Quick Start

1. **Configure your projects parent folder (optional):**
   ```bash
   cp .env.example .env
   # Edit PROJECTS_DIR to point to your folder of game repos (e.g., ~/Development/Personal)
   ```

2. **Build and start the container:**
   ```bash
   docker compose up --build -d
   ```

3. **Index the OpenGameArt metadata** (either click **Sync OGA Index** in the Web UI, or run it in the terminal to see the summary):
   ```bash
   docker compose exec gamefoundry python -m app.indexer
   ```

4. **Open the Web UI:**
   Visit [http://localhost:8000](http://localhost:8000) (API docs at [http://localhost:8000/docs](http://localhost:8000/docs)).

## Project Context Layout

When you save a Style Bible for a project mounted under `/projects/<name>`, `gamefoundry` writes a small, git-friendly YAML file inside that repo:

```text
<your-game-repo>/
└── .gamefoundry/
    └── project.yaml
```

## License

MIT
