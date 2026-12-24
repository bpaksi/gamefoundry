from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.concept import (
    ConceptError,
    ConceptStore,
    ConceptValidationError,
    export_sample,
    refine_concept,
    start_concept,
    update_references,
)
from src.config import Settings
from src.gameart import GameArtError, get_asset, get_facets, search_assets
from src.model.client import ModelHostClient
from src.projects import (
    ProjectError,
    ProjectStore,
    create_project,
    critique_project,
    get_project,
    list_projects,
    research,
    update_art_direction,
)
from src.references import (
    ReferencesError,
    get_reference,
    list_collections,
    search_references,
)


class SearchArtInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: str | None = Field(
        default=None,
        description=(
            "Search query (supports multi-word and hyphenated terms across art, SFX, music)."
        ),
    )
    type: str | None = Field(
        default=None,
        description=(
            "Optional comma-separated art types or modality aliases "
            "(e.g. 'image', 'sfx', 'audio', '2D Art', 'Sound Effect', 'Music')."
        ),
    )
    license: str | None = Field(
        default=None,
        description="Optional comma-separated license filter (e.g. 'CC0', 'CC-BY 4.0').",
    )
    tags: str | None = Field(
        default=None,
        description="Optional comma-separated tags filter.",
    )
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of results to return.")
    offset: int = Field(default=0, ge=0, description="Pagination offset.")


class GetAssetInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_id: int = Field(..., ge=1, description="Numeric GameArt asset ID.")


class ListFacetsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    top_tags_limit: int = Field(
        default=50,
        ge=1,
        le=200,
        description="Maximum number of top tags to include.",
    )


class StartConceptInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(..., min_length=1, description="Plain-English concept description.")
    limit: int = Field(default=12, ge=1, le=50, description="Maximum initial candidates to return.")
    license: str | None = Field(default=None, description="Optional license filter.")
    type: str | None = Field(default=None, description="Optional art type / modality filter.")


class RefineConceptInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(..., min_length=1, description="Concept session ID.")
    feedback: str = Field(
        ...,
        min_length=1,
        description=(
            "Plain-English refinement turn (e.g. 'bigger, heavier, wolf-like, yellow belt')."
        ),
    )
    limit: int = Field(default=12, ge=1, le=50, description="Maximum refreshed candidates.")
    license: str | None = Field(default=None, description="Optional license filter.")
    type: str | None = Field(default=None, description="Optional art type / modality filter.")


class PinReferenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(..., min_length=1, description="Concept session ID.")
    asset_id: int | None = Field(
        default=None,
        ge=1,
        description="Single asset ID to apply 'action' to (defaults to pinning).",
    )
    action: Literal["pin", "reject", "unpin", "unreject"] = Field(
        default="pin",
        description="Action to apply to 'asset_id' ('pin', 'reject', 'unpin', or 'unreject').",
    )
    pin: list[int] = Field(default_factory=list, description="Additional asset IDs to pin.")
    reject: list[int] = Field(default_factory=list, description="Additional asset IDs to reject.")
    unpin: list[int] = Field(default_factory=list, description="Additional asset IDs to unpin.")
    unreject: list[int] = Field(
        default_factory=list,
        description="Additional asset IDs to unreject.",
    )


class ExportSampleInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(..., min_length=1, description="Concept session ID to export.")


class ListReferenceCollectionsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchReferencesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: str | None = Field(
        default=None,
        description=(
            "Full-text search query across local reference markdown docs, CSV tables, "
            "PDF rulebooks, images, and audio."
        ),
    )
    collection: str | None = Field(
        default=None,
        description=(
            "Optional comma-separated collection filter "
            "(e.g. 'dark-tower-1981', 'return-to-dark-tower', 'ravenloft-i6')."
        ),
    )
    modality: str | None = Field(
        default=None,
        description=(
            "Optional comma-separated modality filter "
            "('document', 'table', 'image', 'sfx', 'audio')."
        ),
    )
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of results to return.")
    offset: int = Field(default=0, ge=0, description="Pagination offset.")


class ListProjectsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateProjectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, description="Human-readable project name.")
    summary: str = Field(default="", description="Optional short project summary.")


class GetProjectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(..., min_length=1, description="Project ID.")


class UpdateArtDirectionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(..., min_length=1, description="Project ID.")
    summary: str | None = Field(default=None, description="Art-direction summary.")
    palette: list[str] | None = Field(default=None, description="Palette anchors.")
    style_notes: list[str] | None = Field(default=None, description="Style notes.")
    character_consistency: list[str] | None = Field(
        default=None,
        description="Character consistency constraints.",
    )
    environment_consistency: list[str] | None = Field(
        default=None,
        description="Environment consistency constraints.",
    )
    negative_notes: list[str] | None = Field(default=None, description="Things to avoid.")
    audio_direction: list[str] | None = Field(default=None, description="Audio direction notes.")


class ResearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=1, description="Research query.")
    collection: str | None = Field(default=None, description="Optional reference collection.")
    project_id: str | None = Field(
        default=None,
        description="Optional project ID for art direction.",
    )
    limit: int = Field(default=8, ge=1, le=20, description="Maximum matches per source.")


class CritiqueProjectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(..., min_length=1, description="Project ID.")
    subject: str = Field(..., min_length=1, description="Concept or asset to critique.")
    notes: str = Field(default="", description="Optional designer notes.")


class GetReferenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ref_id: int | None = Field(
        default=None,
        ge=1,
        description="Numeric reference item ID returned by search_references.",
    )
    path: str | None = Field(
        default=None,
        min_length=1,
        description="Relative reference path (e.g. 'dark-tower-1981/NOTES.md').",
    )
    max_chars: int = Field(
        default=8000,
        ge=200,
        le=50000,
        description="Maximum characters of text content to return.",
    )
    offset_chars: int = Field(
        default=0,
        ge=0,
        description="Character offset for paginating long documents or PDFs.",
    )


@dataclass(frozen=True)
class ToolContext:
    settings: Settings
    store: ConceptStore
    model_client: ModelHostClient | None
    project_store: ProjectStore | None = None


ToolHandler = Callable[[BaseModel, ToolContext], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class MCPToolDefinition:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: ToolHandler

    def to_spec(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_model.model_json_schema(),
        }


async def _handle_search_art(args: BaseModel, ctx: ToolContext) -> dict[str, Any]:
    parsed = SearchArtInput.model_validate(args)
    return search_assets(
        ctx.settings,
        q=parsed.q,
        art_type=parsed.type,
        license_filter=parsed.license,
        tags=parsed.tags,
        limit=parsed.limit,
        offset=parsed.offset,
    )


async def _handle_get_asset(args: BaseModel, ctx: ToolContext) -> dict[str, Any]:
    parsed = GetAssetInput.model_validate(args)
    return get_asset(ctx.settings, parsed.asset_id)


async def _handle_list_facets(args: BaseModel, ctx: ToolContext) -> dict[str, Any]:
    parsed = ListFacetsInput.model_validate(args)
    return get_facets(ctx.settings, top_tags_limit=parsed.top_tags_limit)


async def _handle_start_concept(args: BaseModel, ctx: ToolContext) -> dict[str, Any]:
    parsed = StartConceptInput.model_validate(args)
    return await start_concept(
        ctx.settings,
        ctx.store,
        ctx.model_client,
        prompt=parsed.prompt,
        limit=parsed.limit,
        license_filter=parsed.license,
        art_type=parsed.type,
    )


async def _handle_refine_concept(args: BaseModel, ctx: ToolContext) -> dict[str, Any]:
    parsed = RefineConceptInput.model_validate(args)
    return await refine_concept(
        ctx.settings,
        ctx.store,
        ctx.model_client,
        parsed.session_id,
        feedback=parsed.feedback,
        limit=parsed.limit,
        license_filter=parsed.license,
        art_type=parsed.type,
    )


async def _handle_pin_reference(args: BaseModel, ctx: ToolContext) -> dict[str, Any]:
    parsed = PinReferenceInput.model_validate(args)
    pin = list(parsed.pin)
    reject = list(parsed.reject)
    unpin = list(parsed.unpin)
    unreject = list(parsed.unreject)

    if parsed.asset_id is not None:
        if parsed.action == "pin":
            pin.append(parsed.asset_id)
        elif parsed.action == "reject":
            reject.append(parsed.asset_id)
        elif parsed.action == "unpin":
            unpin.append(parsed.asset_id)
        elif parsed.action == "unreject":
            unreject.append(parsed.asset_id)

    return update_references(
        ctx.settings,
        ctx.store,
        parsed.session_id,
        pin=pin,
        reject=reject,
        unpin=unpin,
        unreject=unreject,
    )


async def _handle_export_sample(args: BaseModel, ctx: ToolContext) -> dict[str, Any]:
    parsed = ExportSampleInput.model_validate(args)
    return await export_sample(
        ctx.settings,
        ctx.store,
        ctx.model_client,
        parsed.session_id,
    )


async def _handle_list_reference_collections(
    args: BaseModel,
    ctx: ToolContext,
) -> dict[str, Any]:
    ListReferenceCollectionsInput.model_validate(args)
    return list_collections(ctx.settings)


async def _handle_search_references(args: BaseModel, ctx: ToolContext) -> dict[str, Any]:
    parsed = SearchReferencesInput.model_validate(args)
    return search_references(
        ctx.settings,
        q=parsed.q,
        collection=parsed.collection,
        modality=parsed.modality,
        limit=parsed.limit,
        offset=parsed.offset,
    )


def _require_project_store(ctx: ToolContext) -> ProjectStore:
    if ctx.project_store is None:
        raise ProjectError("Project store is not configured")
    return ctx.project_store


async def _handle_list_projects(args: BaseModel, ctx: ToolContext) -> dict[str, Any]:
    ListProjectsInput.model_validate(args)
    items = list_projects(_require_project_store(ctx))
    return {"items": items, "total": len(items)}


async def _handle_create_project(args: BaseModel, ctx: ToolContext) -> dict[str, Any]:
    parsed = CreateProjectInput.model_validate(args)
    return create_project(
        _require_project_store(ctx),
        name=parsed.name,
        summary=parsed.summary,
    )


async def _handle_get_project(args: BaseModel, ctx: ToolContext) -> dict[str, Any]:
    parsed = GetProjectInput.model_validate(args)
    return get_project(_require_project_store(ctx), parsed.project_id)


async def _handle_update_art_direction(args: BaseModel, ctx: ToolContext) -> dict[str, Any]:
    parsed = UpdateArtDirectionInput.model_validate(args)
    payload: dict[str, Any] = {}
    if parsed.summary is not None:
        payload["summary"] = parsed.summary
    if parsed.palette is not None:
        payload["palette"] = parsed.palette
    if parsed.style_notes is not None:
        payload["styleNotes"] = parsed.style_notes
    if parsed.character_consistency is not None:
        payload["characterConsistency"] = parsed.character_consistency
    if parsed.environment_consistency is not None:
        payload["environmentConsistency"] = parsed.environment_consistency
    if parsed.negative_notes is not None:
        payload["negativeNotes"] = parsed.negative_notes
    if parsed.audio_direction is not None:
        payload["audioDirection"] = parsed.audio_direction
    return update_art_direction(_require_project_store(ctx), parsed.project_id, payload)


async def _handle_research(args: BaseModel, ctx: ToolContext) -> dict[str, Any]:
    parsed = ResearchInput.model_validate(args)
    project = None
    if parsed.project_id:
        project = get_project(_require_project_store(ctx), parsed.project_id)
    return research(
        ctx.settings,
        query=parsed.query,
        collection=parsed.collection,
        project=project,
        limit=parsed.limit,
    )


async def _handle_critique_project(args: BaseModel, ctx: ToolContext) -> dict[str, Any]:
    parsed = CritiqueProjectInput.model_validate(args)
    return await critique_project(
        ctx.settings,
        _require_project_store(ctx),
        ctx.model_client,
        parsed.project_id,
        subject=parsed.subject,
        notes=parsed.notes,
    )


async def _handle_get_reference(args: BaseModel, ctx: ToolContext) -> dict[str, Any]:
    parsed = GetReferenceInput.model_validate(args)
    return get_reference(
        ctx.settings,
        ref_id=parsed.ref_id,
        path=parsed.path,
        max_chars=parsed.max_chars,
        offset_chars=parsed.offset_chars,
    )


TOOL_DEFINITIONS: tuple[MCPToolDefinition, ...] = (
    MCPToolDefinition(
        name="search_art",
        description=(
            "Multi-modal search over local GameArt (oga.db) returning candidate images, "
            "SFX, and audio with license, attribution, and file/preview URLs. For sounds, set type "
            "to effects, ambience or music."
        ),
        input_model=SearchArtInput,
        handler=_handle_search_art,
    ),
    MCPToolDefinition(
        name="get_asset",
        description=(
            "Fetch full metadata, file list, local cache status, and formatted "
            "license/attribution credit for a single GameArt asset."
        ),
        input_model=GetAssetInput,
        handler=_handle_get_asset,
    ),
    MCPToolDefinition(
        name="list_facets",
        description="List available GameArt asset types, licenses, and top tags with counts.",
        input_model=ListFacetsInput,
        handler=_handle_list_facets,
    ),
    MCPToolDefinition(
        name="start_concept",
        description=(
            "Start an iterative Concept Session from a plain-English description, building "
            "an initial structured brief and multi-modal candidate set."
        ),
        input_model=StartConceptInput,
        handler=_handle_start_concept,
    ),
    MCPToolDefinition(
        name="refine_concept",
        description=(
            "Apply a plain-English refinement turn to an existing Concept Session, "
            "updating the brief and refreshing candidates while preserving pinned "
            "references and excluding rejected ones."
        ),
        input_model=RefineConceptInput,
        handler=_handle_refine_concept,
    ),
    MCPToolDefinition(
        name="pin_reference",
        description=(
            "Pin, reject, unpin, or unreject GameArt reference assets (images or audio) "
            "on an existing Concept Session."
        ),
        input_model=PinReferenceInput,
        handler=_handle_pin_reference,
    ),
    MCPToolDefinition(
        name="export_sample",
        description=(
            "Export a Sample / Handoff package (gamefoundry.sample.v1) with finalized brief, "
            "tuned image/audio generation prompts, pinned reference paths/URLs, and "
            "license/attribution credits ready for downstream asset generators."
        ),
        input_model=ExportSampleInput,
        handler=_handle_export_sample,
    ),
    MCPToolDefinition(
        name="list_reference_collections",
        description=(
            "List available local reference collections (markdown research, CSV tables, "
            "PDF rulebooks, images, and audio) with counts by modality."
        ),
        input_model=ListReferenceCollectionsInput,
        handler=_handle_list_reference_collections,
    ),
    MCPToolDefinition(
        name="search_references",
        description=(
            "Full-text and media search over Gamefoundry's local reference library "
            "(references.db), returning ranked snippets, section/page labels, and file stream URLs."
        ),
        input_model=SearchReferencesInput,
        handler=_handle_search_references,
    ),
    MCPToolDefinition(
        name="get_reference",
        description=(
            "Read metadata, section/page outline, stream URL, and windowed text content for "
            "a specific local reference document, CSV, PDF, image, or audio file."
        ),
        input_model=GetReferenceInput,
        handler=_handle_get_reference,
    ),
    MCPToolDefinition(
        name="list_projects",
        description="List persistent game-agnostic creative projects and art-direction summaries.",
        input_model=ListProjectsInput,
        handler=_handle_list_projects,
    ),
    MCPToolDefinition(
        name="create_project",
        description="Create a persistent project for art direction, collections, and mood boards.",
        input_model=CreateProjectInput,
        handler=_handle_create_project,
    ),
    MCPToolDefinition(
        name="get_project",
        description="Fetch a project's art direction, collections, mood boards, and notes.",
        input_model=GetProjectInput,
        handler=_handle_get_project,
    ),
    MCPToolDefinition(
        name="update_art_direction",
        description=(
            "Update persistent project art direction, including palette, character, "
            "and environment consistency constraints."
        ),
        input_model=UpdateArtDirectionInput,
        handler=_handle_update_art_direction,
    ),
    MCPToolDefinition(
        name="research",
        description=(
            "Search local references and GameArt with cited sources and optional project "
            "art-direction context."
        ),
        input_model=ResearchInput,
        handler=_handle_research,
    ),
    MCPToolDefinition(
        name="critique_project",
        description=(
            "Critique a concept against project art direction and cited local sources, "
            "falling back to a deterministic review when the model host is offline."
        ),
        input_model=CritiqueProjectInput,
        handler=_handle_critique_project,
    ),
)

_TOOLS_BY_NAME: dict[str, MCPToolDefinition] = {tool.name: tool for tool in TOOL_DEFINITIONS}


class UnknownMCPToolError(LookupError):
    """Raised when a client invokes an unregistered MCP tool name."""


def list_tool_specs() -> list[dict[str, Any]]:
    return [tool.to_spec() for tool in TOOL_DEFINITIONS]


async def call_tool(
    name: str,
    arguments: dict[str, Any] | None,
    *,
    settings: Settings,
    store: ConceptStore,
    model_client: ModelHostClient | None,
    project_store: ProjectStore | None = None,
) -> dict[str, Any]:
    tool = _TOOLS_BY_NAME.get(name)
    if tool is None:
        raise UnknownMCPToolError(f"Unknown MCP tool: {name!r}")

    raw_args = arguments if isinstance(arguments, dict) else {}
    try:
        validated = tool.input_model.model_validate(raw_args)
    except ValidationError as exc:
        error_payload = {
            "error": "validation_error",
            "message": f"Invalid arguments for tool {name!r}",
            "details": exc.errors(),
        }
        return {
            "content": [{"type": "text", "text": json.dumps(error_payload, ensure_ascii=False)}],
            "structuredContent": error_payload,
            "isError": True,
        }

    ctx = ToolContext(
        settings=settings,
        store=store,
        model_client=model_client,
        project_store=project_store,
    )
    try:
        result = await tool.handler(validated, ctx)
    except (
        GameArtError,
        ConceptError,
        ConceptValidationError,
        ReferencesError,
        ProjectError,
    ) as exc:
        error_payload = {
            "error": type(exc).__name__,
            "message": str(exc),
        }
        return {
            "content": [{"type": "text", "text": json.dumps(error_payload, ensure_ascii=False)}],
            "structuredContent": error_payload,
            "isError": True,
        }

    return {
        "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
        "structuredContent": result,
        "isError": False,
    }
