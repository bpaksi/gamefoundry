from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from src.concept.brief import generate_sample_prompts, plan_concept_turn
from src.concept.store import ConceptStore, ConceptValidationError
from src.config import Settings
from src.gameart.cache import resolve_cached_file
from src.gameart.db import AssetNotFoundError
from src.gameart.ondemand import cache_assets
from src.gameart.service import get_asset, search_assets
from src.model.client import ModelHostClient
from src.references import ReferencesUnavailableError, build_reference_context, search_references


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _search_multimodal_candidates(
    settings: Settings,
    *,
    queries: list[str],
    limit: int,
    exclude_ids: set[int],
    license_filter: str | None = None,
    art_type: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Run GameArt search across expanded queries, deduplicating and preserving mixed modalities."""
    clamped_limit = max(1, min(limit, 50))
    effective_queries = [q for q in queries if q.strip()] or [""]

    seen_ids: set[int] = set(exclude_ids)
    candidates: list[dict[str, Any]] = []
    per_query_limit = max(clamped_limit, 12)

    for query in effective_queries:
        result = search_assets(
            settings,
            q=query,
            art_type=art_type,
            license_filter=license_filter,
            limit=per_query_limit,
            offset=0,
        )
        for item in result["items"]:
            asset_id = int(item["id"])
            if asset_id in seen_ids:
                continue
            seen_ids.add(asset_id)
            candidates.append(item)
            if len(candidates) >= clamped_limit * 2:
                break
        if len(candidates) >= clamped_limit * 2:
            break

    # If no explicit art_type filter was given, interleave modalities so images, SFX,
    # and audio surface together in the top slice instead of one modality crowding out others.
    if art_type is None and len(candidates) > clamped_limit:
        buckets: dict[str, list[dict[str, Any]]] = {}
        for item in candidates:
            modality = str(item.get("modality") or "other")
            buckets.setdefault(modality, []).append(item)

        ordered_modalities = ["image", "sfx", "audio", "3d", "document", "other"]
        balanced: list[dict[str, Any]] = []
        while len(balanced) < clamped_limit:
            progressed = False
            for mod in ordered_modalities:
                bucket = buckets.get(mod)
                if bucket:
                    balanced.append(bucket.pop(0))
                    progressed = True
                    if len(balanced) >= clamped_limit:
                        break
            if not progressed:
                break
        final_candidates = balanced
    else:
        final_candidates = candidates[:clamped_limit]

    by_modality: dict[str, int] = {}
    for item in final_candidates:
        mod = str(item.get("modality") or "other")
        by_modality[mod] = by_modality.get(mod, 0) + 1

    return final_candidates, by_modality


def _hydrate_pinned_assets(settings: Settings, pinned_ids: list[int]) -> list[dict[str, Any]]:
    hydrated: list[dict[str, Any]] = []
    for asset_id in pinned_ids:
        try:
            hydrated.append(get_asset(settings, asset_id))
        except AssetNotFoundError:
            continue
    return hydrated


def _search_local_references(
    settings: Settings,
    *,
    queries: list[str],
    limit: int = 6,
) -> list[dict[str, Any]]:
    """Search local reference collections across queries, failing softly if unindexed."""
    seen_ids: set[int] = set()
    matches: list[dict[str, Any]] = []
    for query in queries:
        if not query.strip():
            continue
        try:
            result = search_references(settings, q=query, limit=limit, offset=0)
        except ReferencesUnavailableError:
            return []
        for item in result.get("items") or []:
            item_id = int(item["id"])
            if item_id in seen_ids:
                continue
            seen_ids.add(item_id)
            matches.append(item)
            if len(matches) >= limit:
                return matches
    return matches


async def start_concept(
    settings: Settings,
    store: ConceptStore,
    model_client: ModelHostClient | None,
    *,
    prompt: str,
    limit: int = 12,
    license_filter: str | None = None,
    art_type: str | None = None,
) -> dict[str, Any]:
    """Start a new iterative concept session from a plain-English description."""
    cleaned_prompt = prompt.strip()
    if not cleaned_prompt:
        raise ConceptValidationError("Concept prompt must not be empty")

    ref_context, _ = build_reference_context(
        settings,
        cleaned_prompt,
        max_results=4,
        max_chars=2500,
    )
    brief, search_queries, model_used, fallback_reason = await plan_concept_turn(
        model_client,
        current_brief=None,
        user_text=cleaned_prompt,
        reference_context=ref_context,
    )
    candidates, by_modality = _search_multimodal_candidates(
        settings,
        queries=search_queries,
        limit=limit,
        exclude_ids=set(),
        license_filter=license_filter,
        art_type=art_type,
    )
    reference_matches = _search_local_references(
        settings,
        queries=[cleaned_prompt, *search_queries],
        limit=6,
    )

    now = _utc_now()
    session_id = f"concept-{uuid.uuid4().hex[:12]}"
    session: dict[str, Any] = {
        "id": session_id,
        "createdAt": now,
        "updatedAt": now,
        "initialPrompt": cleaned_prompt,
        "brief": brief,
        "searchQueries": search_queries,
        "turns": [
            {
                "turn": 1,
                "kind": "initial",
                "input": cleaned_prompt,
                "searchQueries": search_queries,
                "modelUsed": model_used,
                "fallbackReason": fallback_reason,
                "timestamp": now,
            }
        ],
        "pinnedIds": [],
        "rejectedIds": [],
        "pinnedAssets": [],
        "candidates": candidates,
        "candidatesByModality": by_modality,
        "referenceMatches": reference_matches,
        "modelUsed": model_used,
        "fallbackReason": fallback_reason,
    }
    return store.save(session)


def get_concept(store: ConceptStore, session_id: str) -> dict[str, Any]:
    """Fetch an existing concept session."""
    return store.load(session_id)


def list_concepts(store: ConceptStore) -> list[dict[str, Any]]:
    """List saved concept sessions."""
    return store.list_sessions()


async def refine_concept(
    settings: Settings,
    store: ConceptStore,
    model_client: ModelHostClient | None,
    session_id: str,
    *,
    feedback: str,
    limit: int = 12,
    license_filter: str | None = None,
    art_type: str | None = None,
) -> dict[str, Any]:
    """Apply a plain-English refinement turn, preserving pinned refs and excluding rejected ones."""
    cleaned_feedback = feedback.strip()
    if not cleaned_feedback:
        raise ConceptValidationError("Refinement feedback must not be empty")

    session = store.load(session_id)
    current_subject = str((session.get("brief") or {}).get("subject") or "").strip()
    ref_query = f"{current_subject} {cleaned_feedback}".strip()
    ref_context, _ = build_reference_context(
        settings,
        ref_query,
        max_results=4,
        max_chars=2500,
    )
    brief, search_queries, model_used, fallback_reason = await plan_concept_turn(
        model_client,
        current_brief=session.get("brief") or {},
        user_text=cleaned_feedback,
        reference_context=ref_context,
    )

    pinned_ids = [int(i) for i in (session.get("pinnedIds") or [])]
    rejected_ids = [int(i) for i in (session.get("rejectedIds") or [])]

    candidates, by_modality = _search_multimodal_candidates(
        settings,
        queries=search_queries,
        limit=limit,
        exclude_ids=set(rejected_ids),
        license_filter=license_filter,
        art_type=art_type,
    )
    reference_matches = _search_local_references(
        settings,
        queries=[ref_query, *search_queries],
        limit=6,
    )

    now = _utc_now()
    turns = list(session.get("turns") or [])
    turns.append(
        {
            "turn": len(turns) + 1,
            "kind": "refine",
            "input": cleaned_feedback,
            "searchQueries": search_queries,
            "modelUsed": model_used,
            "fallbackReason": fallback_reason,
            "timestamp": now,
        }
    )

    session["updatedAt"] = now
    session["brief"] = brief
    session["searchQueries"] = search_queries
    session["turns"] = turns
    session["pinnedIds"] = pinned_ids
    session["rejectedIds"] = rejected_ids
    session["pinnedAssets"] = _hydrate_pinned_assets(settings, pinned_ids)
    session["candidates"] = candidates
    session["candidatesByModality"] = by_modality
    session["referenceMatches"] = reference_matches
    session["modelUsed"] = model_used
    session["fallbackReason"] = fallback_reason
    return store.save(session)


def update_references(
    settings: Settings,
    store: ConceptStore,
    session_id: str,
    *,
    pin: list[int] | None = None,
    reject: list[int] | None = None,
    unpin: list[int] | None = None,
    unreject: list[int] | None = None,
) -> dict[str, Any]:
    """Pin, reject, unpin, or unreject candidate assets on a concept session."""
    pin_list = list(pin or [])
    reject_list = list(reject or [])
    unpin_list = list(unpin or [])
    unreject_list = list(unreject or [])

    if not (pin_list or reject_list or unpin_list or unreject_list):
        raise ConceptValidationError(
            "Provide at least one asset id to pin, reject, unpin, or unreject"
        )

    session = store.load(session_id)

    # Validate that any newly pinned asset exists in oga.db.
    for asset_id in pin_list:
        get_asset(settings, asset_id)

    pinned_ids = [int(i) for i in (session.get("pinnedIds") or [])]
    rejected_ids = [int(i) for i in (session.get("rejectedIds") or [])]

    for asset_id in pin_list:
        if asset_id not in pinned_ids:
            pinned_ids.append(asset_id)
        if asset_id in rejected_ids:
            rejected_ids.remove(asset_id)

    for asset_id in reject_list:
        if asset_id not in rejected_ids:
            rejected_ids.append(asset_id)
        if asset_id in pinned_ids:
            pinned_ids.remove(asset_id)

    for asset_id in unpin_list:
        if asset_id in pinned_ids:
            pinned_ids.remove(asset_id)

    for asset_id in unreject_list:
        if asset_id in rejected_ids:
            rejected_ids.remove(asset_id)

    rejected_set = set(rejected_ids)
    filtered_candidates = [
        item
        for item in (session.get("candidates") or [])
        if int(item.get("id", -1)) not in rejected_set
    ]
    by_modality: dict[str, int] = {}
    for item in filtered_candidates:
        mod = str(item.get("modality") or "other")
        by_modality[mod] = by_modality.get(mod, 0) + 1

    session["updatedAt"] = _utc_now()
    session["pinnedIds"] = pinned_ids
    session["rejectedIds"] = rejected_ids
    if settings.ondemand_cache and pin_list:
        session["cacheReports"] = cache_assets(settings, pin_list)
    session["pinnedAssets"] = _hydrate_pinned_assets(settings, pinned_ids)
    session["candidates"] = filtered_candidates
    session["candidatesByModality"] = by_modality
    return store.save(session)


async def export_sample(
    settings: Settings,
    store: ConceptStore,
    model_client: ModelHostClient | None,
    session_id: str,
) -> dict[str, Any]:
    """Export a Sample / Handoff JSON package ready for downstream asset generators."""
    session = store.load(session_id)
    brief = session.get("brief") or {}
    pinned_ids = [int(i) for i in (session.get("pinnedIds") or [])]
    cache_reports = cache_assets(settings, pinned_ids) if settings.ondemand_cache else []
    pinned_assets = _hydrate_pinned_assets(settings, pinned_ids)
    reference_matches = list(session.get("referenceMatches") or [])

    prompts, model_used, fallback_reason = await generate_sample_prompts(
        model_client,
        brief=brief,
        pinned_assets=pinned_assets,
        reference_matches=reference_matches,
    )

    references: list[dict[str, Any]] = []
    references_by_modality: dict[str, list[dict[str, Any]]] = {
        "images": [],
        "sfx": [],
        "audio": [],
        "other": [],
    }
    attributions: list[dict[str, Any]] = []
    seen_credit_keys: set[tuple[int, str]] = set()

    for asset in pinned_assets:
        asset_id = int(asset["id"])
        files_with_paths: list[dict[str, Any]] = []
        for file_entry in asset.get("files") or []:
            name = str(file_entry.get("name") or "")
            cached_path = (
                resolve_cached_file(
                    settings.hf_cache_dir,
                    asset_id,
                    name,
                    allowed_names={name},
                )
                if name
                else None
            )
            files_with_paths.append(
                {
                    "name": name,
                    "url": file_entry.get("url", ""),
                    "streamUrl": file_entry.get("streamUrl", ""),
                    "mediaType": file_entry.get("mediaType", "application/octet-stream"),
                    "cached": cached_path is not None,
                    "localPath": str(cached_path) if cached_path is not None else None,
                }
            )

        ref_entry = {
            "id": asset_id,
            "title": asset.get("title", ""),
            "artType": asset.get("artType", ""),
            "modality": asset.get("modality", "other"),
            "author": asset.get("author", ""),
            "url": asset.get("url", ""),
            "licenses": asset.get("licenses", []),
            "previewUrls": asset.get("previewUrls", []),
            "files": files_with_paths,
            "attribution": asset.get("attribution", {}),
        }
        references.append(ref_entry)

        modality = str(asset.get("modality") or "other")
        if modality == "image":
            references_by_modality["images"].append(ref_entry)
        elif modality == "sfx":
            references_by_modality["sfx"].append(ref_entry)
        elif modality == "audio":
            references_by_modality["audio"].append(ref_entry)
        else:
            references_by_modality["other"].append(ref_entry)

        attribution = asset.get("attribution") or {}
        credit_line = str(attribution.get("creditLine") or "").strip()
        key = (asset_id, credit_line)
        if credit_line and key not in seen_credit_keys:
            seen_credit_keys.add(key)
            attributions.append(
                {
                    "assetId": asset_id,
                    "title": asset.get("title", ""),
                    "author": asset.get("author", ""),
                    "licenses": asset.get("licenses", []),
                    "required": bool(attribution.get("required", True)),
                    "creditLine": credit_line,
                    "sourceUrl": asset.get("url", ""),
                }
            )

    required_credits = [item["creditLine"] for item in attributions if item["required"]]
    all_credits = [item["creditLine"] for item in attributions]

    return {
        "schemaVersion": "gamefoundry.sample.v1",
        "sessionId": session["id"],
        "exportedAt": _utc_now(),
        "initialPrompt": session.get("initialPrompt", ""),
        "turnCount": len(session.get("turns") or []),
        "brief": brief,
        "prompts": prompts,
        "references": references,
        "referencesByModality": references_by_modality,
        "localReferences": reference_matches,
        "cacheReports": cache_reports,
        "attributions": attributions,
        "creditsText": "\n".join(required_credits) if required_credits else "",
        "allCreditsText": "\n".join(all_credits) if all_credits else "",
        "modelUsed": model_used,
        "fallbackReason": fallback_reason,
    }
