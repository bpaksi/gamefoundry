from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from src.config import Settings
from src.model.client import ModelHostClient
from src.references import (
    ReferencesError,
    build_reference_context,
    get_reference,
    list_collections,
    search_references,
)

REFERENCE_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "list_reference_collections",
        "search_references",
        "get_reference",
    }
)


def build_reference_openai_tools() -> list[dict[str, Any]]:
    """OpenAI-compatible function tool schemas for local AI models to search local references."""
    return [
        {
            "type": "function",
            "function": {
                "name": "list_reference_collections",
                "description": (
                    "List available local reference collections (e.g. game research, rulebooks, "
                    "card tables, image and audio references) with item counts."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_references",
                "description": (
                    "Search local reference documents, CSV tables, PDFs, images, and audio using "
                    "full-text search. Returns ranked excerpts with collection, path, section, "
                    "and streamUrl."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "q": {
                            "type": "string",
                            "description": "Keywords or phrase to search for.",
                        },
                        "collection": {
                            "type": "string",
                            "description": "Optional collection name filter.",
                        },
                        "modality": {
                            "type": "string",
                            "description": (
                                "Optional modality filter: document, table, image, sfx, audio."
                            ),
                        },
                        "limit": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 20,
                            "default": 6,
                        },
                    },
                    "required": ["q"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_reference",
                "description": (
                    "Read full or windowed text content, section headings, and metadata for a "
                    "specific local reference item by ref_id or path."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "ref_id": {
                            "type": "integer",
                            "description": "Numeric reference item ID from search_references.",
                        },
                        "path": {
                            "type": "string",
                            "description": (
                                "Relative reference path (e.g. 'dark-tower-1981/NOTES.md')."
                            ),
                        },
                        "max_chars": {
                            "type": "integer",
                            "minimum": 200,
                            "maximum": 16000,
                            "default": 4000,
                        },
                        "offset_chars": {
                            "type": "integer",
                            "minimum": 0,
                            "default": 0,
                        },
                    },
                },
            },
        },
    ]


def extract_latest_user_query(messages: list[dict[str, Any]]) -> str:
    """Extract plain text from the most recent user message (handles multimodal content arrays)."""
    for message in reversed(messages):
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, str) and content.strip():
            return content.strip()
        if isinstance(content, list):
            parts = [
                str(part.get("text") or "").strip()
                for part in content
                if isinstance(part, dict) and part.get("type") == "text"
            ]
            joined = " ".join(p for p in parts if p)
            if joined:
                return joined
    return ""


def inject_reference_context(
    settings: Settings,
    payload: Mapping[str, Any],
    *,
    collection: str | None = None,
    limit: int = 5,
    max_chars: int = 4500,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Search references for the latest user query and inject grounded system context."""
    forwarded = dict(payload)
    raw_messages = forwarded.get("messages")
    messages = [dict(m) for m in raw_messages] if isinstance(raw_messages, list) else []

    query = extract_latest_user_query(messages)
    if not query:
        return forwarded, []

    context_text, matched_refs = build_reference_context(
        settings,
        query,
        collection=collection,
        max_results=limit,
        max_chars=max_chars,
    )
    if not context_text:
        return forwarded, []

    ref_message = {"role": "system", "content": context_text}
    insert_at = 0
    while insert_at < len(messages) and messages[insert_at].get("role") == "system":
        insert_at += 1
    messages.insert(insert_at, ref_message)
    forwarded["messages"] = messages
    return forwarded, matched_refs


def _execute_reference_tool(
    settings: Settings,
    name: str,
    raw_arguments: Any,
    *,
    default_collection: str | None = None,
) -> dict[str, Any]:
    args: dict[str, Any]
    if isinstance(raw_arguments, str):
        try:
            parsed = json.loads(raw_arguments) if raw_arguments.strip() else {}
            args = parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {"error": "invalid_arguments", "message": "Tool arguments were not valid JSON"}
    elif isinstance(raw_arguments, dict):
        args = raw_arguments
    else:
        args = {}

    try:
        if name == "list_reference_collections":
            return list_collections(settings)
        if name == "search_references":
            col = args.get("collection") or default_collection
            limit = int(args.get("limit") or 6)
            return search_references(
                settings,
                q=args.get("q"),
                collection=str(col) if col else None,
                modality=str(args["modality"]) if args.get("modality") else None,
                limit=max(1, min(limit, 20)),
                offset=0,
            )
        if name == "get_reference":
            ref_id = int(args["ref_id"]) if args.get("ref_id") is not None else None
            path = str(args["path"]) if args.get("path") else None
            max_chars = int(args.get("max_chars") or 4000)
            offset_chars = int(args.get("offset_chars") or 0)
            return get_reference(
                settings,
                ref_id=ref_id,
                path=path,
                max_chars=max(200, min(max_chars, 16000)),
                offset_chars=max(0, offset_chars),
            )
    except (ReferencesError, ValueError, TypeError) as exc:
        return {"error": type(exc).__name__, "message": str(exc)}

    return {"error": "unknown_tool", "message": f"Unknown reference tool: {name}"}


def _merge_tools(
    existing_tools: Any,
    reference_tools: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    combined: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    if isinstance(existing_tools, list):
        for tool in existing_tools:
            if isinstance(tool, dict):
                fn = tool.get("function")
                if isinstance(fn, dict) and isinstance(fn.get("name"), str):
                    seen_names.add(fn["name"])
                combined.append(tool)
    for tool in reference_tools:
        name = tool["function"]["name"]
        if name not in seen_names:
            combined.append(tool)
            seen_names.add(name)
    return combined


async def run_reference_tool_chat(
    client: ModelHostClient,
    settings: Settings,
    payload: Mapping[str, Any],
    *,
    collection: str | None = None,
    max_rounds: int = 4,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run a bounded OpenAI tool-calling loop so a local AI can search & read references."""
    working = dict(payload)
    raw_messages = working.get("messages")
    messages: list[dict[str, Any]] = (
        [dict(m) for m in raw_messages] if isinstance(raw_messages, list) else []
    )
    working["messages"] = messages
    working["tools"] = _merge_tools(working.get("tools"), build_reference_openai_tools())

    tool_trace: list[dict[str, Any]] = []
    response: dict[str, Any] = {}

    for _ in range(max_rounds + 1):
        response = await client.chat_completions(working)
        choices = response.get("choices")
        if not isinstance(choices, list) or not choices:
            break
        first = choices[0]
        if not isinstance(first, dict):
            break
        assistant_msg = first.get("message")
        if not isinstance(assistant_msg, dict):
            break
        tool_calls = assistant_msg.get("tool_calls")
        if not isinstance(tool_calls, list) or not tool_calls:
            break

        # Only intercept if every tool call belongs to Gamefoundry's reference toolset.
        call_names = [
            str((tc.get("function") or {}).get("name") or "")
            for tc in tool_calls
            if isinstance(tc, dict)
        ]
        if not call_names or any(name not in REFERENCE_TOOL_NAMES for name in call_names):
            break

        messages.append(assistant_msg)
        for idx, tc in enumerate(tool_calls):
            fn = tc.get("function") if isinstance(tc, dict) else {}
            name = str(fn.get("name") or "")
            raw_args = fn.get("arguments")
            call_id = str(tc.get("id") or f"ref-call-{len(tool_trace) + idx + 1}")
            result = _execute_reference_tool(
                settings,
                name,
                raw_args,
                default_collection=collection,
            )
            tool_trace.append(
                {
                    "tool": name,
                    "arguments": raw_args,
                    "ok": "error" not in result,
                }
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": name,
                    "content": json.dumps(result, ensure_ascii=False),
                }
            )
        working["messages"] = messages

    return response, tool_trace
