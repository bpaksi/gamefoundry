from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, Request, Response, status
from fastapi.responses import JSONResponse

from src.mcp.tools import UnknownMCPToolError, call_tool, list_tool_specs

MCP_PROTOCOL_VERSION = "2025-03-26"
SUPPORTED_PROTOCOL_VERSIONS = frozenset({"2025-03-26", "2024-11-05"})
SERVER_INFO = {
    "name": "gamefoundry",
    "version": "0.2.0",
}

router = APIRouter(tags=["mcp"])


def _jsonrpc_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(
    req_id: Any,
    code: int,
    message: str,
    data: Any = None,
) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _wants_sse_only(accept_header: str) -> bool:
    lower = accept_header.lower()
    return "text/event-stream" in lower and "application/json" not in lower


def _format_response(
    payload: dict[str, Any] | list[dict[str, Any]],
    *,
    accept_header: str,
    session_id: str | None = None,
    status_code: int = status.HTTP_200_OK,
) -> Response:
    headers: dict[str, str] = {}
    if session_id:
        headers["MCP-Session-Id"] = session_id

    if _wants_sse_only(accept_header):
        messages = payload if isinstance(payload, list) else [payload]
        body = "".join(
            f"event: message\ndata: {json.dumps(msg, ensure_ascii=False)}\n\n"
            for msg in messages
        )
        return Response(
            content=body,
            status_code=status_code,
            media_type="text/event-stream",
            headers=headers,
        )

    return JSONResponse(content=payload, status_code=status_code, headers=headers)


async def _dispatch_message(
    message: Any,
    request: Request,
) -> tuple[dict[str, Any] | None, str | None]:
    """Process a single JSON-RPC 2.0 request or notification."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _jsonrpc_error(None, -32600, "Invalid JSON-RPC 2.0 request"), None

    method = message.get("method")
    if not isinstance(method, str) or not method.strip():
        return _jsonrpc_error(message.get("id"), -32600, "Missing JSON-RPC method"), None

    has_id = "id" in message and message["id"] is not None
    req_id = message.get("id")
    params = message.get("params")
    if params is None:
        params = {}
    elif not isinstance(params, dict):
        if not has_id:
            return None, None
        return _jsonrpc_error(req_id, -32602, "JSON-RPC params must be an object"), None

    # Notifications (no id) require no JSON-RPC response body.
    if not has_id or method.startswith("notifications/"):
        return None, None

    if method == "initialize":
        requested_version = params.get("protocolVersion")
        protocol_version = (
            requested_version
            if isinstance(requested_version, str)
            and requested_version in SUPPORTED_PROTOCOL_VERSIONS
            else MCP_PROTOCOL_VERSION
        )
        session_id = request.headers.get("mcp-session-id") or f"mcp-{uuid.uuid4().hex[:16]}"
        return (
            _jsonrpc_result(
                req_id,
                {
                    "protocolVersion": protocol_version,
                    "capabilities": {
                        "tools": {"listChanged": False},
                    },
                    "serverInfo": SERVER_INFO,
                },
            ),
            session_id,
        )

    if method == "ping":
        return _jsonrpc_result(req_id, {}), None

    if method == "tools/list":
        return _jsonrpc_result(req_id, {"tools": list_tool_specs()}), None

    if method == "tools/call":
        tool_name = params.get("name")
        if not isinstance(tool_name, str) or not tool_name.strip():
            return _jsonrpc_error(req_id, -32602, "tools/call requires a non-empty 'name'"), None
        arguments = params.get("arguments")
        if arguments is not None and not isinstance(arguments, dict):
            return _jsonrpc_error(req_id, -32602, "tools/call 'arguments' must be an object"), None
        try:
            tool_result = await call_tool(
                tool_name,
                arguments,
                settings=request.app.state.settings,
                store=request.app.state.concept_store,
                model_client=getattr(request.app.state, "model_client", None),
                project_store=getattr(request.app.state, "project_store", None),
            )
        except UnknownMCPToolError as exc:
            return _jsonrpc_error(req_id, -32602, str(exc)), None
        return _jsonrpc_result(req_id, tool_result), None

    return _jsonrpc_error(req_id, -32601, f"Method not found: {method}"), None


@router.post("/mcp")
async def post_mcp(request: Request) -> Response:
    accept_header = request.headers.get("accept", "")
    incoming_session_id = request.headers.get("mcp-session-id")

    try:
        raw_body = await request.body()
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return _format_response(
            _jsonrpc_error(None, -32700, f"Parse error: {exc}"),
            accept_header=accept_header,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if isinstance(payload, list):
        if not payload:
            return _format_response(
                _jsonrpc_error(None, -32600, "Empty JSON-RPC batch"),
                accept_header=accept_header,
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        responses: list[dict[str, Any]] = []
        session_id = incoming_session_id
        for item in payload:
            resp, new_session_id = await _dispatch_message(item, request)
            if new_session_id:
                session_id = new_session_id
            if resp is not None:
                responses.append(resp)
        if not responses:
            return Response(status_code=status.HTTP_202_ACCEPTED)
        return _format_response(responses, accept_header=accept_header, session_id=session_id)

    resp, new_session_id = await _dispatch_message(payload, request)
    session_id = new_session_id or incoming_session_id
    if resp is None:
        headers = {"MCP-Session-Id": session_id} if session_id else None
        return Response(status_code=status.HTTP_202_ACCEPTED, headers=headers)

    return _format_response(resp, accept_header=accept_header, session_id=session_id)


@router.delete("/mcp")
async def delete_mcp() -> Response:
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/mcp")
async def get_mcp() -> Response:
    return Response(
        status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
        headers={"Allow": "POST, DELETE"},
    )
