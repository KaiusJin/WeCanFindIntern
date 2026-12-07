import httpx
import pytest

from wecanfindintern.llm import embeddings
from wecanfindintern.llm.embeddings import EmbeddingConfig, EmbeddingGateway


def _gateway(dimensions: int = 3) -> EmbeddingGateway:
    return EmbeddingGateway(
        EmbeddingConfig.from_values(
            provider="Ollama",
            model="qwen3-embedding:0.6b",
            dimensions=dimensions,
            api_key=None,
            api_base="http://localhost:11434",
        )
    )


def _response(status: int, body: dict) -> httpx.Response:
    return httpx.Response(status, json=body, request=httpx.Request("POST", "http://x"))


def test_ollama_is_started_when_not_running(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"post": 0, "started": 0}

    def post(url, json, timeout):
        calls["post"] += 1
        if calls["post"] == 1:
            raise httpx.ConnectError("refused")
        return _response(200, {"embeddings": [[1.0, 0.0, 0.0]]})

    def start(base):
        calls["started"] += 1
        return True

    monkeypatch.setattr(embeddings.httpx, "post", post)
    monkeypatch.setattr(embeddings, "ensure_local_ollama", start)
    assert _gateway().embed_texts(["hello"]) == [[1.0, 0.0, 0.0]]
    assert calls == {"post": 2, "started": 1}


def test_ollama_errors_explain_the_fix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        embeddings.httpx,
        "post",
        lambda url, json, timeout: _response(
            400, {"error": "dimensions 1792 exceeds embedding length 1024"}
        ),
    )
    with pytest.raises(RuntimeError, match="Lower the dimensions"):
        _gateway(1792).embed_texts(["hello"])

    def refused(url, json, timeout):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(embeddings.httpx, "post", refused)
    monkeypatch.setattr(embeddings, "ensure_local_ollama", lambda base: False)
    with pytest.raises(RuntimeError, match="Ollama is not running"):
        _gateway().embed_texts(["hello"])


def test_remote_ollama_is_never_launched() -> None:
    assert embeddings.ensure_local_ollama("http://gpu-box:11434") is False
