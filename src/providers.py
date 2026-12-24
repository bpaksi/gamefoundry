from __future__ import annotations

from typing import Any

from src.config import Settings
from src.model.client import NO_MODEL_REASON

# Read-only registry. Paid providers are listed for planning only and are never called.
PROVIDER_REGISTRY: tuple[dict[str, Any], ...] = (
    {
        "id": "local-gameart",
        "modality": "image-audio",
        "kind": "retrieval",
        "status": "implemented",
        "cost": {"currency": "USD", "unit": "request", "amount": 0, "billing": "local"},
        "notes": "Searches oga.db and streams locally cached files when present.",
    },
    {
        "id": "museums",
        "modality": "image",
        "kind": "retrieval",
        "status": "implemented",
        "cost": {"currency": "USD", "unit": "request", "amount": 0, "billing": "free"},
        "notes": "Public-domain works from museums with open APIs. Sends the search words only.",
    },
    {
        "id": "local-references",
        "modality": "document-image-audio",
        "kind": "retrieval",
        "status": "implemented",
        "cost": {"currency": "USD", "unit": "request", "amount": 0, "billing": "local"},
        "notes": "Searches personal reference collections, including PDF rulebooks.",
    },
    {
        "id": "local-model-host",
        "modality": "text",
        "kind": "generation",
        "status": "implemented",
        "cost": {"currency": "USD", "unit": "token", "amount": 0, "billing": "local"},
        "notes": "Optional and off by default. Proxy to the model at MODEL_HOST_URL.",
    },
    {
        "id": "concept-lab",
        "modality": "prompt-handoff",
        "kind": "planning",
        "status": "implemented",
        "cost": {"currency": "USD", "unit": "session", "amount": 0, "billing": "local"},
        "notes": "Produces gamefoundry.sample.v1 packages for downstream generators.",
    },
    {
        "id": "nano-banana",
        "modality": "image",
        "kind": "generation",
        "status": "proposed",
        "cost": {"currency": "USD", "unit": "image", "amount": None, "billing": "external"},
        "notes": "Existing sample export is shaped for this class of generator; no live calls.",
    },
    {
        "id": "external-image",
        "modality": "image",
        "kind": "generation",
        "status": "proposed",
        "cost": {"currency": "USD", "unit": "image", "amount": None, "billing": "external"},
        "notes": "Requires explicit approval before any paid request.",
    },
    {
        "id": "external-voice",
        "modality": "voice",
        "kind": "generation",
        "status": "proposed",
        "cost": {"currency": "USD", "unit": "second", "amount": None, "billing": "external"},
        "notes": "Requires explicit approval before any paid request.",
    },
    {
        "id": "external-sfx",
        "modality": "sfx",
        "kind": "generation",
        "status": "proposed",
        "cost": {"currency": "USD", "unit": "clip", "amount": None, "billing": "external"},
        "notes": "Requires explicit approval before any paid request.",
    },
    {
        "id": "external-music",
        "modality": "music",
        "kind": "generation",
        "status": "proposed",
        "cost": {"currency": "USD", "unit": "clip", "amount": None, "billing": "external"},
        "notes": "Requires explicit approval before any paid request.",
    },
)


def list_providers(settings: Settings, *, model_host_available: bool) -> dict[str, Any]:
    providers: list[dict[str, Any]] = []
    for spec in PROVIDER_REGISTRY:
        item = dict(spec)
        if spec["id"] == "local-model-host":
            item["available"] = model_host_available
            item["endpoint"] = settings.model_host_url or None
            if not settings.model_host_url:
                item["reason"] = NO_MODEL_REASON
        elif spec["status"] == "implemented":
            item["available"] = True
        else:
            item["available"] = False
            item["reason"] = "Proposed only; GameFoundry will not call paid providers unasked"
        providers.append(item)
    return {
        "providers": providers,
        "policy": {
            "paidCallsRequireApproval": True,
            "simulateMissingProviders": False,
            "preserveExistingIntegrations": True,
        },
    }
