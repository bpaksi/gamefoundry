from __future__ import annotations

from typing import Any

from src.config import Settings
from src.gameart import check_gameart_health
from src.mcp.tools import TOOL_DEFINITIONS
from src.providers import list_providers
from src.references import check_references_health

SERVICE_VERSION = "0.4.0"

IMPLEMENTED_CAPABILITIES: tuple[dict[str, str], ...] = (
    {"id": "health", "endpoint": "GET /health", "status": "implemented"},
    {"id": "gameart-search", "endpoint": "GET /api/art/search", "status": "implemented"},
    {"id": "gameart-asset", "endpoint": "GET /api/art/assets/{id}", "status": "implemented"},
    {
        "id": "gameart-file",
        "endpoint": "GET /api/art/assets/{id}/files/{name}",
        "status": "implemented",
    },
    {
        "id": "catalog-media-fill",
        "endpoint": "POST /api/art/assets/{id}/cache",
        "status": "implemented",
    },
    {"id": "gameart-facets", "endpoint": "GET /api/art/facets", "status": "implemented"},
    {"id": "museum-search", "endpoint": "GET /api/museums/search", "status": "implemented"},
    {
        "id": "museum-work",
        "endpoint": "GET /api/museums/{museum}/works/{id}",
        "status": "implemented",
    },
    {"id": "mouth-map", "endpoint": "POST /api/mouth-map", "status": "implemented"},
    {"id": "references", "endpoint": "/api/references/*", "status": "implemented"},
    {"id": "concepts", "endpoint": "/api/concepts/*", "status": "implemented"},
    {"id": "model-proxy", "endpoint": "/v1/*", "status": "implemented"},
    {"id": "mcp", "endpoint": "POST /mcp", "status": "implemented"},
    {"id": "projects", "endpoint": "/api/projects/*", "status": "implemented"},
    {"id": "research", "endpoint": "POST /api/research", "status": "implemented"},
    {"id": "capabilities", "endpoint": "GET /api/capabilities", "status": "implemented"},
    {"id": "diagnostics", "endpoint": "GET /api/diagnostics", "status": "implemented"},
    {"id": "providers", "endpoint": "GET /api/providers", "status": "implemented"},
)

PROPOSED_CAPABILITIES: tuple[dict[str, str], ...] = (
    {
        "id": "paid-generation",
        "endpoint": "POST /api/providers/{id}/generate",
        "status": "proposed",
        "notes": "Unified image/voice/sfx/music generation with cost quotes.",
    },
)


def availability_status(
    *,
    gameart: dict[str, Any],
    model_host: dict[str, Any],
) -> str:
    """Only what was asked for and is not working counts.

    An empty media cache, no reference library and no model are all normal, and each says so in
    its own part of the payload.
    """
    if not gameart.get("ready"):
        return "unavailable"
    if model_host.get("configured") and not model_host.get("available"):
        return "degraded"
    return "ready"


def optional_parts(state: Any) -> dict[str, Any]:
    """Parts that report on themselves and never change `status`. Nothing is asked for this."""
    return {"museums": state.museums.health(), "mouthMap": state.mouth_maps.health()}


def build_health_payload(
    settings: Settings,
    model_host: dict[str, Any],
    optional: dict[str, Any],
) -> dict[str, Any]:
    gameart = check_gameart_health(settings)
    references = check_references_health(settings)
    status = availability_status(gameart=gameart, model_host=model_host)
    return {
        "ok": True,
        "status": status,
        "service": "gamefoundry",
        "version": SERVICE_VERSION,
        "gameart": gameart,
        "references": references,
        "modelHost": model_host,
        **optional,
    }


def build_capabilities(
    settings: Settings,
    model_host: dict[str, Any],
    optional: dict[str, Any],
) -> dict[str, Any]:
    health = build_health_payload(settings, model_host, optional)
    return {
        "service": "gamefoundry",
        "version": SERVICE_VERSION,
        "status": health["status"],
        "contract": "docs/INTEGRATION_CONTRACT.md",
        "compatibility": {
            "preservedPrefixes": ["/health", "/api/art", "/api/concepts", "/v1", "/mcp"],
            "additiveFields": True,
        },
        "mcp": {
            "endpoint": "/mcp",
            "protocolVersions": ["2025-03-26", "2024-11-05"],
            "tools": [tool.name for tool in TOOL_DEFINITIONS],
        },
        "implemented": list(IMPLEMENTED_CAPABILITIES),
        "proposed": list(PROPOSED_CAPABILITIES),
        "availability": {
            "gameart": health["gameart"],
            "references": health["references"],
            "modelHost": health["modelHost"],
            **optional,
        },
    }


def build_diagnostics(
    settings: Settings,
    model_host: dict[str, Any],
    optional: dict[str, Any],
) -> dict[str, Any]:
    health = build_health_payload(settings, model_host, optional)
    issues: list[dict[str, str]] = []
    recovery: list[str] = []

    if not health["gameart"].get("ready"):
        issues.append({"id": "oga-db-missing", "severity": "error"})
        recovery.append(f"Put oga.db in {settings.data_dir} and restart GameFoundry.")
    media = health["gameart"].get("mediaCache") or {}
    if health["gameart"].get("ready") and not media.get("ready"):
        issues.append({"id": "catalog-media-uncached", "severity": "warning"})
        recovery.append(
            "Catalog search still works. Use previewUrls until local media is cached. "
            "Do not download the full corpus without owner approval."
        )
    if not health["references"].get("ready"):
        issues.append({"id": "references-unindexed", "severity": "warning"})
        recovery.append(
            f"POST /api/references/reindex after placing files in {settings.references_dir}."
        )
    elif health["references"].get("stale"):
        issues.append({"id": "references-stale", "severity": "warning"})
        recovery.append("POST /api/references/reindex to refresh the local reference index.")
    if model_host.get("configured") and not model_host.get("available"):
        issues.append({"id": "model-host-offline", "severity": "warning"})
        recovery.append(
            f"Check the model at {model_host.get('url')}, or unset MODEL_HOST_URL. "
            "Concept Lab and critique use their built-in rules meanwhile."
        )

    for museum_id, museum in health["museums"].items():
        if museum["available"] is False:
            issues.append({"id": f"museum-{museum_id}", "severity": "warning"})
            recovery.append(f"{museum['reason']}. Search again later; the rest still works.")

    return {
        "service": "gamefoundry",
        "version": SERVICE_VERSION,
        "status": health["status"],
        "health": health,
        "issues": issues,
        "recovery": recovery,
        "providers": list_providers(
            settings,
            model_host_available=bool(model_host.get("available")),
        ),
        "dataDir": str(settings.data_dir),
    }
