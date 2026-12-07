import httpx
import pytest

from roleflux.llm import warmup


def _ok(url, json, timeout):
    return httpx.Response(200, json={}, request=httpx.Request("POST", url))


def test_warm_ollama_loads_chat_or_embedding_model(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    monkeypatch.setattr(warmup, "ensure_local_ollama", lambda base: True)
    monkeypatch.setattr(
        warmup.httpx,
        "post",
        lambda url, json, timeout: calls.append((url, json)) or _ok(url, json, timeout),
    )
    assert warmup.warm_ollama("llama3:8b", api_base="http://localhost:11434/v1")
    assert warmup.warm_ollama("qwen3-embedding:0.6b", embedding=True)
    assert calls[0] == (
        "http://localhost:11434/api/generate",
        {"model": "llama3:8b", "keep_alive": "30m"},
    )
    assert calls[1][0].endswith("/api/embed") and calls[1][1]["input"] == []


def test_warm_ollama_skips_when_ollama_cannot_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(warmup, "ensure_local_ollama", lambda base: False)
    assert warmup.warm_ollama("llama3:8b") is False


def test_cli_login_opens_a_terminal_with_the_sign_in_command(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    launched = []
    monkeypatch.setattr(warmup.sys, "platform", "darwin")
    monkeypatch.setattr(warmup, "resolve_executable", lambda provider: "/opt/bin/claude")
    monkeypatch.setattr(warmup.tempfile, "mkdtemp", lambda prefix: str(tmp_path))
    monkeypatch.setattr(warmup.subprocess, "Popen", lambda args, **kw: launched.append(args))
    warmup.open_cli_login("ClaudeCodeCLI")
    assert launched[0][:3] == ["open", "-a", "Terminal"]
    assert "/opt/bin/claude auth login" in (tmp_path / "sign-in.command").read_text()


def test_cli_login_rejects_unknown_or_missing_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError):
        warmup.open_cli_login("Bash")
    monkeypatch.setattr(warmup, "resolve_executable", lambda provider: None)
    with pytest.raises(FileNotFoundError):
        warmup.open_cli_login("CodexCLI")
