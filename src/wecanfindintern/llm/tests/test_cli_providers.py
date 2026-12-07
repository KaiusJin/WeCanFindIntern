"""CLI providers, driven through real subprocesses running fake ``codex``/``claude`` scripts."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from wecanfindintern.llm import cli_providers
from wecanfindintern.llm.gateway import LLMError, complete_json, stream_text

FAKE_CLAUDE = r"""
import json, sys
args = sys.argv[1:]
prompt = sys.stdin.read()
log = {"args": args, "prompt": prompt}
open(__LOG__, "w").write(json.dumps(log))
if "NOT_LOGGED_IN" in prompt:
    print(json.dumps({"type": "result", "is_error": True,
          "result": "Not logged in · Please run /login"}))
    sys.exit(1)
if "stream-json" in args:
    for piece in ["Hel", "lo"]:
        print(json.dumps({"type": "stream_event", "event": {"type": "content_block_delta",
              "delta": {"type": "text_delta", "text": piece}}}), flush=True)
    print(json.dumps({"type": "result", "is_error": False, "result": "Hello"}))
else:
    print(json.dumps({"type": "result", "is_error": False,
          "result": "```json\n{\"answer\": 42}\n```",
          "usage": {"input_tokens": 10, "cache_read_input_tokens": 5, "output_tokens": 3}}))
"""

FAKE_CODEX = r"""
import json, sys
args = sys.argv[1:]
prompt = sys.stdin.read()
open(__LOG__, "w").write(json.dumps({"args": args, "prompt": prompt}))
if "SLOW" in prompt:
    import time; time.sleep(30)
if "MODEL_TOO_NEW" in prompt:
    print(json.dumps({"type": "error", "message": json.dumps({"type": "error", "status": 400,
          "error": {"message": "The 'x' model requires a newer version of Codex."}})}))
    print("ERROR: boom", file=sys.stderr)
    sys.exit(1)
print(json.dumps({"type": "thread.started"}))
print(json.dumps({"type": "item.completed", "item": {"type": "reasoning", "text": "thinking"}}))
print(json.dumps({"type": "item.completed",
      "item": {"type": "agent_message", "text": "{\"answer\": 7}"}}))
print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 20, "output_tokens": 4}}))
"""


def _install(tmp_path: Path, name: str, body: str) -> tuple[Path, Path]:
    log = tmp_path / f"{name}.log"
    script = tmp_path / name
    script.write_text(f"#!{sys.executable}\n" + body.replace("__LOG__", repr(str(log))))
    script.chmod(0o755)
    return script, log


@pytest.fixture
def fake_claude(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    script, log = _install(tmp_path, "claude", FAKE_CLAUDE)
    monkeypatch.setenv("WCFI_CLAUDE_PATH", str(script))
    monkeypatch.setenv("CLAUDECODE", "1")  # must not leak into the child
    return log


@pytest.fixture
def fake_codex(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    script, log = _install(tmp_path, "codex", FAKE_CODEX)
    monkeypatch.setenv("WCFI_CODEX_PATH", str(script))
    return log


def test_claude_complete_json(fake_claude: Path) -> None:
    result = complete_json(
        provider="ClaudeCodeCLI",
        model_name="sonnet",
        api_key=None,
        system_prompt="SYSTEM",
        user_prompt="USER",
    )
    assert result.data == {"answer": 42}
    assert result.usage == {"prompt_tokens": 15, "completion_tokens": 3, "total_tokens": 18}
    log = json.loads(fake_claude.read_text())
    args = log["args"]
    assert log["prompt"] == "USER"
    assert args[args.index("--tools") + 1] == ""
    assert args[args.index("--model") + 1] == "sonnet"
    assert args[args.index("--system-prompt") + 1].startswith("SYSTEM")
    assert "--no-session-persistence" in args


def test_claude_blank_model_uses_cli_default(fake_claude: Path) -> None:
    complete_json(
        provider="ClaudeCodeCLI", model_name="", api_key=None, system_prompt="S", user_prompt="U"
    )
    assert "--model" not in json.loads(fake_claude.read_text())["args"]


def test_claude_error_is_reported(fake_claude: Path) -> None:
    with pytest.raises(LLMError, match="Not logged in"):
        complete_json(
            provider="ClaudeCodeCLI",
            model_name="",
            api_key=None,
            system_prompt="S",
            user_prompt="NOT_LOGGED_IN",
        )


def test_claude_stream_yields_deltas(fake_claude: Path) -> None:
    chunks = list(
        stream_text(
            provider="ClaudeCodeCLI",
            model_name="",
            api_key=None,
            system_prompt="S",
            user_prompt="U",
        )
    )
    assert chunks == ["Hel", "lo"]


def test_claude_child_env_drops_parent_session_vars(fake_claude: Path) -> None:
    env = cli_providers._child_env("/opt/x/claude")
    assert "CLAUDECODE" not in env
    assert env["PATH"].split(":")[0] == "/opt/x"


def test_codex_complete_json(fake_codex: Path) -> None:
    result = complete_json(
        provider="CodexCLI",
        model_name="gpt-5.5",
        api_key=None,
        system_prompt="SYSTEM",
        user_prompt="USER",
    )
    assert result.data == {"answer": 7}
    assert result.usage["total_tokens"] == 24
    log = json.loads(fake_codex.read_text())
    args = log["args"]
    assert args[0] == "exec" and args[-1] == "-"
    assert args[args.index("--sandbox") + 1] == "read-only"
    assert args[args.index("--model") + 1] == "gpt-5.5"
    assert "SYSTEM" in log["prompt"] and log["prompt"].rstrip().endswith("USER")


def test_codex_error_surfaces_provider_message(fake_codex: Path) -> None:
    with pytest.raises(LLMError, match="requires a newer version of Codex"):
        complete_json(
            provider="CodexCLI",
            model_name="",
            api_key=None,
            system_prompt="S",
            user_prompt="MODEL_TOO_NEW",
        )


def test_codex_stream_yields_final_message(fake_codex: Path) -> None:
    chunks = list(
        stream_text(
            provider="CodexCLI", model_name="", api_key=None, system_prompt="S", user_prompt="U"
        )
    )
    assert chunks == ['{"answer": 7}']


def test_timeout_kills_the_cli(fake_codex: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli_providers, "MIN_TIMEOUT_SECONDS", 1.0)
    with pytest.raises(LLMError, match="did not answer within"):
        complete_json(
            provider="CodexCLI",
            model_name="",
            api_key=None,
            system_prompt="S",
            user_prompt="SLOW",
            timeout_seconds=1.0,
        )


def test_missing_executable(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("WCFI_CODEX_PATH", str(tmp_path / "nope"))
    with pytest.raises(LLMError, match="Codex CLI was not found"):
        complete_json(
            provider="CodexCLI", model_name="", api_key=None, system_prompt="S", user_prompt="U"
        )
    status = cli_providers.cli_status("CodexCLI")
    assert status.installed is False


def test_status_reports_version(fake_claude: Path) -> None:
    status = cli_providers.cli_status("ClaudeCodeCLI")
    assert status.installed is True
    assert status.path is not None
