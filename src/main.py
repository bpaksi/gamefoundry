from __future__ import annotations

from typing import Any

from fastapi import FastAPI

from src.api.art import router as art_router
from src.api.concepts import router as concepts_router
from src.api.mouthmap import router as mouthmap_router
from src.api.museums import router as museums_router
from src.api.projects import router as projects_router
from src.api.references import router as references_router
from src.api.system import router as system_router
from src.api.v1 import router as v1_router
from src.concept import ConceptStore
from src.config import Settings, load_settings
from src.mcp import mcp_router
from src.model.client import ModelHostClient
from src.mouthmap import MouthMaps
from src.museums import Museums
from src.ops import SERVICE_VERSION, build_health_payload, optional_parts
from src.projects import ProjectStore


def create_app(
    settings: Settings | None = None,
    *,
    model_client: ModelHostClient | None = None,
    concept_store: ConceptStore | None = None,
    project_store: ProjectStore | None = None,
    museums: Museums | None = None,
    mouth_maps: MouthMaps | None = None,
) -> FastAPI:
    app = FastAPI(
        title="Gamefoundry",
        version=SERVICE_VERSION,
        description="Game-agnostic concept research, GameArt search, and local model-host API/MCP.",
    )
    cfg = settings or load_settings()
    app.state.settings = cfg
    app.state.model_client = model_client or ModelHostClient.from_settings(cfg)
    app.state.concept_store = concept_store or ConceptStore(cfg.data_dir / "concepts")
    app.state.project_store = project_store or ProjectStore(cfg.data_dir / "projects")
    app.state.museums = museums or Museums()
    app.state.mouth_maps = mouth_maps or MouthMaps(cfg.rhubarb_path)
    app.include_router(art_router)
    app.include_router(museums_router)
    app.include_router(mouthmap_router)
    app.include_router(concepts_router)
    app.include_router(references_router)
    app.include_router(projects_router)
    app.include_router(system_router)
    app.include_router(v1_router)
    app.include_router(mcp_router)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        current_cfg: Settings = app.state.settings
        current_model_client: ModelHostClient = app.state.model_client
        model_host = await current_model_client.check_health()
        return build_health_payload(current_cfg, model_host, optional_parts(app.state))

    return app


app = create_app()
