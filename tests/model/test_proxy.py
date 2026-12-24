from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

from src.config import load_settings
from src.main import create_app
from src.model.client import ModelHostClient
from src.model.presets import DEFAULT_PRESETS


def _make_app_client(
    tmp_path: Path,
    handler: Any,
    extra_env: dict[str, str] | None = None,
) -> TestClient:
    env = {
        "DATA_DIR": str(tmp_path),
        "MODEL_HOST_URL": "http://mock-model-host:11434/v1",
        **(extra_env or {}),
    }
    settings = load_settings(env)
    transport = httpx.MockTransport(handler)
    model_client = ModelHostClient.from_settings(settings, transport=transport)
    return TestClient(create_app(settings, model_client=model_client))


def test_v1_models_combines_upstream_and_aliases(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/v1/models"
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [
                    {"id": "llama3.2", "object": "model", "owned_by": "ollama"},
                    {"id": "llava", "object": "model", "owned_by": "ollama"},
                ],
            },
        )

    client = _make_app_client(tmp_path, handler, {"GAMEART_PROMPT_MODEL": "qwen2.5:14b"})
    response = client.get("/v1/models")
    assert response.status_code == 200
    body = response.json()
    assert body["object"] == "list"

    by_id = {item["id"]: item for item in body["data"]}
    assert "llama3.2" in by_id
    assert "llava" in by_id
    assert "gameart-prompt" in by_id
    assert "gameart-vision" in by_id
    assert "gameart-critique" in by_id
    assert by_id["gameart-prompt"]["owned_by"] == "gamefoundry"
    assert by_id["gameart-prompt"]["gamefoundry_preset"]["target_model"] == "qwen2.5:14b"


def test_v1_chat_completions_resolves_alias_and_forwards_params(tmp_path: Path) -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/v1/chat/completions"
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "model": captured["body"]["model"],
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Isometric forest prompt."},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    client = _make_app_client(tmp_path, handler, {"GAMEART_PROMPT_MODEL": "qwen2.5:14b"})
    response = client.post(
        "/v1/chat/completions",
        json={
            "model": "gameart-prompt",
            "messages": [
                {"role": "system", "content": "Keep response under 80 words."},
                {"role": "user", "content": "Forest clearing props."},
            ],
            "temperature": 0.4,
            "max_tokens": 256,
            "top_p": 0.9,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["choices"][0]["message"]["content"] == "Isometric forest prompt."

    sent = captured["body"]
    assert sent["model"] == "qwen2.5:14b"
    assert sent["temperature"] == 0.4
    assert sent["max_tokens"] == 256
    assert sent["top_p"] == 0.9
    assert sent["messages"][0]["role"] == "system"
    expected_prefix = DEFAULT_PRESETS["gameart-prompt"].system_prompt
    assert sent["messages"][0]["content"].startswith(expected_prefix)
    assert "Keep response under 80 words." in sent["messages"][0]["content"]
    assert sent["messages"][1] == {"role": "user", "content": "Forest clearing props."}


def test_v1_chat_completions_raw_model_passthrough(tmp_path: Path) -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-raw",
                "object": "chat.completion",
                "model": "mistral:latest",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Raw reply."},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    client = _make_app_client(tmp_path, handler)
    response = client.post(
        "/v1/chat/completions",
        json={
            "model": "mistral:latest",
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )
    assert response.status_code == 200
    assert captured["body"]["model"] == "mistral:latest"
    assert captured["body"]["messages"] == [{"role": "user", "content": "Hello"}]


def test_v1_chat_completions_streaming_passthrough(tmp_path: Path) -> None:
    sse_payload = (
        'data: {"id":"chatcmpl-1","choices":[{"delta":{"content":"Hi"}}]}\n\n'
        "data: [DONE]\n\n"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        assert body["stream"] is True
        assert body["model"] == DEFAULT_PRESETS["gameart-prompt"].upstream_model
        return httpx.Response(
            200,
            content=sse_payload.encode("utf-8"),
            headers={"content-type": "text/event-stream"},
        )

    client = _make_app_client(tmp_path, handler)
    response = client.post(
        "/v1/chat/completions",
        json={
            "model": "gameart-prompt",
            "messages": [{"role": "user", "content": "Stream a prompt"}],
            "stream": True,
        },
    )
    assert response.status_code == 200
    assert "text/event-stream" in response.headers["content-type"]
    assert "data: [DONE]" in response.text


def test_v1_endpoints_handle_offline_upstream(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    client = _make_app_client(tmp_path, handler)

    models_resp = client.get("/v1/models")
    assert models_resp.status_code == 503
    models_err = models_resp.json()["error"]
    assert models_err["type"] == "model_host_unavailable"
    assert models_err["code"] == "model_host_offline"

    chat_resp = client.post(
        "/v1/chat/completions",
        json={
            "model": "gameart-prompt",
            "messages": [{"role": "user", "content": "Test"}],
        },
    )
    assert chat_resp.status_code == 503
    chat_err = chat_resp.json()["error"]
    assert chat_err["type"] == "model_host_unavailable"

    stream_resp = client.post(
        "/v1/chat/completions",
        json={
            "model": "gameart-prompt",
            "messages": [{"role": "user", "content": "Test"}],
            "stream": True,
        },
    )
    assert stream_resp.status_code == 503
    assert stream_resp.json()["error"]["type"] == "model_host_unavailable"


def test_v1_chat_completions_handles_upstream_4xx_and_5xx(tmp_path: Path) -> None:
    def handler_404(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404,
            json={"error": {"message": "model 'missing-model' not found"}},
        )

    client_404 = _make_app_client(tmp_path, handler_404)
    resp_404 = client_404.post(
        "/v1/chat/completions",
        json={
            "model": "missing-model",
            "messages": [{"role": "user", "content": "Test"}],
        },
    )
    assert resp_404.status_code == 404
    err_404 = resp_404.json()["error"]
    assert err_404["type"] == "upstream_error"
    assert "missing-model" in err_404["message"]

    def handler_500(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="internal backend failure")

    client_500 = _make_app_client(tmp_path, handler_500)
    resp_500 = client_500.post(
        "/v1/chat/completions",
        json={
            "model": "gameart-prompt",
            "messages": [{"role": "user", "content": "Test"}],
        },
    )
    assert resp_500.status_code == 502
    err_500 = resp_500.json()["error"]
    assert err_500["type"] == "upstream_error"
    assert "internal backend failure" in err_500["message"]


def test_health_reports_online_and_offline_model_host(tmp_path: Path) -> None:
    def online_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [
                    {"id": "llama3.2", "object": "model"},
                    {"id": "llava", "object": "model"},
                ],
            },
        )

    online_client = _make_app_client(tmp_path, online_handler)
    online_resp = online_client.get("/health")
    assert online_resp.status_code == 200
    online_host = online_resp.json()["modelHost"]
    assert online_host == {
        "available": True,
        "configured": True,
        "url": "http://mock-model-host:11434/v1",
        "models": ["llama3.2", "llava"],
    }

    def offline_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    offline_client = _make_app_client(tmp_path, offline_handler)
    offline_resp = offline_client.get("/health")
    assert offline_resp.status_code == 200
    offline_host = offline_resp.json()["modelHost"]
    assert offline_host["available"] is False
    assert offline_host["url"] == "http://mock-model-host:11434/v1"
    assert offline_host["models"] == []
    assert "reason" in offline_host and offline_host["reason"]

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Timed out", request=request)

    timeout_client = _make_app_client(tmp_path, timeout_handler)
    timeout_resp = timeout_client.get("/health")
    assert timeout_resp.status_code == 200
    timeout_host = timeout_resp.json()["modelHost"]
    assert timeout_host["available"] is False
    assert "Timed out" in timeout_host["reason"]
