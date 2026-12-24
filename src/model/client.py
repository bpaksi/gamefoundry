from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from typing import Any

import httpx

from src.config import DEFAULT_MODEL_HOST_HEALTH_TIMEOUT, DEFAULT_MODEL_HOST_TIMEOUT, Settings
from src.model.presets import (
    DEFAULT_PRESETS,
    ModelPreset,
    ResolvedModelRequest,
    build_presets,
    resolve_model_request,
)

NO_MODEL_REASON = "No model is set"


class ModelHostError(Exception):
    """Structured error raised when the upstream model host is unavailable or fails."""

    def __init__(
        self,
        message: str,
        *,
        error_type: str = "model_host_unavailable",
        status_code: int = 503,
        code: str | None = None,
        upstream_status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.error_type = error_type
        self.status_code = status_code
        self.code = code
        self.upstream_status = upstream_status

    def to_openai_error(self) -> dict[str, Any]:
        return {
            "error": {
                "message": self.message,
                "type": self.error_type,
                "code": self.code,
            }
        }


def _extract_upstream_error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        text = response.text.strip()
        return text or f"Upstream model host returned HTTP {response.status_code}"

    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict) and isinstance(err.get("message"), str) and err["message"].strip():
            return err["message"].strip()
        if isinstance(err, str) and err.strip():
            return err.strip()
        detail = body.get("detail")
        if isinstance(detail, str) and detail.strip():
            return detail.strip()
        message = body.get("message")
        if isinstance(message, str) and message.strip():
            return message.strip()

    return f"Upstream model host returned HTTP {response.status_code}"


class ModelHostClient:
    """Async client for proxying OpenAI-compatible requests to a local model host."""

    def __init__(
        self,
        base_url: str,
        presets: Mapping[str, ModelPreset] | None = None,
        *,
        timeout: float = DEFAULT_MODEL_HOST_TIMEOUT,
        health_timeout: float = DEFAULT_MODEL_HOST_HEALTH_TIMEOUT,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self.presets: dict[str, ModelPreset] = (
            dict(presets) if presets is not None else dict(DEFAULT_PRESETS)
        )
        self.timeout = timeout
        self.health_timeout = health_timeout
        self._transport = transport

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ModelHostClient:
        return cls(
            base_url=settings.model_host_url,
            presets=build_presets(settings=settings),
            timeout=settings.model_host_timeout,
            health_timeout=settings.model_host_health_timeout,
            transport=transport,
        )

    @property
    def configured(self) -> bool:
        return bool(self.base_url)

    def _make_client(self, timeout: float) -> httpx.AsyncClient:
        if not self.configured:
            raise ModelHostError(message=NO_MODEL_REASON, code="model_host_not_set")
        return httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout,
            transport=self._transport,
        )

    def _raise_for_upstream_status(self, response: httpx.Response) -> None:
        if response.status_code < 400:
            return
        message = _extract_upstream_error_message(response)
        status_code = response.status_code if 400 <= response.status_code < 500 else 502
        raise ModelHostError(
            message=message,
            error_type="upstream_error",
            status_code=status_code,
            code="upstream_http_error",
            upstream_status=response.status_code,
        )

    def prepare_chat_payload(
        self,
        payload: Mapping[str, Any],
    ) -> tuple[dict[str, Any], ResolvedModelRequest]:
        model = str(payload.get("model", ""))
        raw_messages = payload.get("messages", [])
        messages = [dict(msg) for msg in raw_messages] if isinstance(raw_messages, list) else []
        resolved = resolve_model_request(model, messages, self.presets)
        forwarded = dict(payload)
        forwarded["model"] = resolved.upstream_model
        forwarded["messages"] = resolved.messages
        return forwarded, resolved

    async def list_upstream_models(self) -> list[dict[str, Any]]:
        try:
            async with self._make_client(self.timeout) as client:
                response = await client.get("/models")
        except httpx.TimeoutException as exc:
            raise ModelHostError(
                message=f"Timed out connecting to model host at {self.base_url}",
                error_type="model_host_unavailable",
                status_code=503,
                code="model_host_timeout",
            ) from exc
        except httpx.HTTPError as exc:
            raise ModelHostError(
                message=f"Unable to reach model host at {self.base_url}: {exc}",
                error_type="model_host_unavailable",
                status_code=503,
                code="model_host_offline",
            ) from exc

        self._raise_for_upstream_status(response)

        try:
            body = response.json()
        except ValueError as exc:
            raise ModelHostError(
                message="Upstream model host returned invalid JSON for /models",
                error_type="invalid_upstream_response",
                status_code=502,
                code="invalid_upstream_json",
            ) from exc

        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, list):
            raise ModelHostError(
                message="Upstream model host /models response missing 'data' list",
                error_type="invalid_upstream_response",
                status_code=502,
                code="invalid_upstream_payload",
            )

        return [item for item in data if isinstance(item, dict)]

    async def list_models(self) -> dict[str, Any]:
        upstream_models = await self.list_upstream_models()
        seen_ids = {
            item["id"] for item in upstream_models if isinstance(item.get("id"), str)
        }

        combined: list[dict[str, Any]] = list(upstream_models)
        for preset in self.presets.values():
            if preset.alias in seen_ids:
                continue
            combined.append(
                {
                    "id": preset.alias,
                    "object": "model",
                    "created": 0,
                    "owned_by": "gamefoundry",
                    "gamefoundry_preset": {
                        "target_model": preset.upstream_model,
                        "description": preset.description,
                        "has_system_prompt": bool(preset.system_prompt),
                    },
                }
            )

        return {
            "object": "list",
            "data": combined,
        }

    async def chat_completions(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        forwarded, _ = self.prepare_chat_payload(payload)
        try:
            async with self._make_client(self.timeout) as client:
                response = await client.post("/chat/completions", json=forwarded)
        except httpx.TimeoutException as exc:
            raise ModelHostError(
                message=f"Timed out waiting for model host at {self.base_url}",
                error_type="model_host_unavailable",
                status_code=503,
                code="model_host_timeout",
            ) from exc
        except httpx.HTTPError as exc:
            raise ModelHostError(
                message=f"Unable to reach model host at {self.base_url}: {exc}",
                error_type="model_host_unavailable",
                status_code=503,
                code="model_host_offline",
            ) from exc

        self._raise_for_upstream_status(response)

        try:
            body = response.json()
        except ValueError as exc:
            raise ModelHostError(
                message="Upstream model host returned invalid JSON for /chat/completions",
                error_type="invalid_upstream_response",
                status_code=502,
                code="invalid_upstream_json",
            ) from exc

        if not isinstance(body, dict):
            raise ModelHostError(
                message="Upstream model host returned unexpected /chat/completions payload",
                error_type="invalid_upstream_response",
                status_code=502,
                code="invalid_upstream_payload",
            )

        return body

    async def open_chat_completions_stream(
        self,
        payload: Mapping[str, Any],
    ) -> AsyncIterator[bytes]:
        forwarded, _ = self.prepare_chat_payload(payload)
        client = self._make_client(self.timeout)
        stream_cm = client.stream("POST", "/chat/completions", json=forwarded)
        try:
            response = await stream_cm.__aenter__()
        except httpx.TimeoutException as exc:
            await client.aclose()
            raise ModelHostError(
                message=f"Timed out waiting for model host at {self.base_url}",
                error_type="model_host_unavailable",
                status_code=503,
                code="model_host_timeout",
            ) from exc
        except httpx.HTTPError as exc:
            await client.aclose()
            raise ModelHostError(
                message=f"Unable to reach model host at {self.base_url}: {exc}",
                error_type="model_host_unavailable",
                status_code=503,
                code="model_host_offline",
            ) from exc

        if response.status_code >= 400:
            try:
                await response.aread()
                self._raise_for_upstream_status(response)
            finally:
                await stream_cm.__aexit__(None, None, None)
                await client.aclose()

        async def _iter_chunks() -> AsyncIterator[bytes]:
            try:
                async for chunk in response.aiter_bytes():
                    if chunk:
                        yield chunk
            finally:
                await stream_cm.__aexit__(None, None, None)
                await client.aclose()

        return _iter_chunks()

    async def check_health(self) -> dict[str, Any]:
        """Probe upstream /models without raising; always returns a structured status dict."""
        if not self.configured:
            return {
                "available": False,
                "configured": False,
                "url": None,
                "models": [],
                "reason": NO_MODEL_REASON,
            }
        try:
            async with self._make_client(self.health_timeout) as client:
                response = await client.get("/models")
        except httpx.TimeoutException:
            return {
                "available": False,
                "configured": True,
                "url": self.base_url,
                "models": [],
                "reason": f"Timed out connecting to model host ({self.health_timeout:g}s)",
            }
        except httpx.HTTPError as exc:
            return {
                "available": False,
                "configured": True,
                "url": self.base_url,
                "models": [],
                "reason": f"Unable to reach model host: {exc}",
            }

        if response.status_code >= 400:
            return {
                "available": False,
                "configured": True,
                "url": self.base_url,
                "models": [],
                "reason": f"Upstream model host returned HTTP {response.status_code}",
            }

        try:
            body = response.json()
        except ValueError:
            return {
                "available": False,
                "configured": True,
                "url": self.base_url,
                "models": [],
                "reason": "Invalid JSON response from upstream model host",
            }

        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, list):
            return {
                "available": False,
                "configured": True,
                "url": self.base_url,
                "models": [],
                "reason": "Unexpected /models payload from upstream model host",
            }

        model_ids = [
            item["id"]
            for item in data
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        ]
        return {
            "available": True,
            "configured": True,
            "url": self.base_url,
            "models": model_ids,
        }
