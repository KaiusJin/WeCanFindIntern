"""Codex CLI and Claude Code CLI as LLM providers.

Both CLIs run headless on the user's own subscription login, so no API key is
needed. Each call starts one subprocess:

- the prompt goes in on stdin (planner prompts are too long for argv);
- it runs in an empty temporary directory with tools disabled or sandboxed
  read-only, so the agent can only answer, never act;
- sessions are not persisted, and the process is killed on timeout.

Executables are found through ``WCFI_CODEX_PATH`` / ``WCFI_CLAUDE_PATH``, then
``PATH``, then common install folders, because a desktop app started from the
Finder does not inherit the shell's ``PATH``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from wecanfindintern.llm.json_utils import parse_json

__all__ = [
    "CliProviderError",
    "CliStatus",
    "cli_complete_json",
    "cli_status",
    "cli_stream_text",
    "resolve_executable",
]

# The CLIs load a large agent harness on start; allow for that on top of the model call.
MIN_TIMEOUT_SECONDS = 120.0
STATUS_TIMEOUT_SECONDS = 10.0
JSON_ONLY_INSTRUCTION = (
    "\n\nReturn only the JSON value itself: no markdown fences, no prose before or after it."
)

_EXECUTABLES = {"CodexCLI": "codex", "ClaudeCodeCLI": "claude"}
_PATH_ENV = {"CodexCLI": "WCFI_CODEX_PATH", "ClaudeCodeCLI": "WCFI_CLAUDE_PATH"}
_DISPLAY = {"CodexCLI": "Codex CLI", "ClaudeCodeCLI": "Claude Code CLI"}
# Variables a parent Claude Code session sets; inherited, they make a nested CLI misbehave.
_STRIPPED_ENV_PREFIXES = ("CLAUDECODE", "CLAUDE_CODE_")


class CliProviderError(RuntimeError):
    """A CLI provider is missing, failed, timed out, or returned no answer."""


def _common_dirs() -> list[Path]:
    home = Path.home()
    return [
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
        home / ".local/bin",
        home / ".claude/local",
        home / ".npm-global/bin",
        home / ".bun/bin",
        home / ".volta/bin",
    ]


def resolve_executable(provider: str) -> str | None:
    """Absolute path of the provider's CLI, or ``None`` when it is not installed."""

    name = _EXECUTABLES[provider]
    override = os.environ.get(_PATH_ENV[provider], "").strip()
    if override:
        path = Path(override).expanduser()
        return str(path) if path.is_file() and os.access(path, os.X_OK) else None
    found = shutil.which(name)
    if found:
        return found
    for folder in _common_dirs():
        candidate = folder / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _require_executable(provider: str) -> str:
    path = resolve_executable(provider)
    if path is None:
        raise CliProviderError(
            f"{_DISPLAY[provider]} was not found. Install it, or set "
            f"{_PATH_ENV[provider]} to the path of the `{_EXECUTABLES[provider]}` executable."
        )
    return path


def _child_env(executable: str) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(_STRIPPED_ENV_PREFIXES)
    }
    # Script-based installs (`#!/usr/bin/env node`) need their own folder and the
    # usual tool folders on PATH even when the app was started without a shell.
    extra = [str(Path(executable).parent), *(str(folder) for folder in _common_dirs())]
    env["PATH"] = os.pathsep.join([*extra, env.get("PATH", "")])
    return env


def _timeout(timeout_seconds: float) -> float:
    return max(MIN_TIMEOUT_SECONDS, timeout_seconds)


# ---------------------------------------------------------------------------
# Command lines
# ---------------------------------------------------------------------------


def _claude_command(
    executable: str, *, model: str, system_prompt: str, stream: bool
) -> list[str]:
    command = [
        executable,
        "-p",
        "--tools",
        "",
        "--no-session-persistence",
        "--strict-mcp-config",
        "--system-prompt",
        system_prompt,
    ]
    if stream:
        command += ["--output-format", "stream-json", "--verbose", "--include-partial-messages"]
    else:
        command += ["--output-format", "json"]
    if model:
        command += ["--model", model]
    return command


def _codex_command(executable: str, *, model: str, workdir: str) -> list[str]:
    command = [
        executable,
        "exec",
        "--json",
        "--skip-git-repo-check",
        "--ephemeral",
        "--sandbox",
        "read-only",
        "--cd",
        workdir,
    ]
    if model:
        command += ["--model", model]
    command.append("-")  # read the prompt from stdin
    return command


def _codex_prompt(system_prompt: str, user_prompt: str) -> str:
    """Codex exec has no system-prompt flag, so the instructions lead the prompt."""

    return (
        "Follow these instructions exactly. Answer directly from the text below; "
        "do not run commands, read files, or browse.\n\n"
        f"<instructions>\n{system_prompt}\n</instructions>\n\n{user_prompt}"
    )


# ---------------------------------------------------------------------------
# Output parsing
# ---------------------------------------------------------------------------


def _json_lines(text: str) -> Iterator[dict[str, Any]]:
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            yield event


def _claude_usage(usage: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(usage, dict):
        return {}
    prompt = sum(
        int(usage.get(key) or 0)
        for key in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    )
    completion = int(usage.get("output_tokens") or 0)
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
    }


def _codex_usage(usage: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(usage, dict):
        return {}
    prompt = int(usage.get("input_tokens") or 0)
    completion = int(usage.get("output_tokens") or 0)
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
    }


def parse_claude_result(stdout: str) -> tuple[str, dict[str, Any]]:
    """Text and token usage from ``claude -p --output-format json``."""

    result: dict[str, Any] | None = None
    for event in _json_lines(stdout):
        if event.get("type") == "result" or "result" in event:
            result = event
    if result is None:
        raise CliProviderError("Claude Code CLI returned no result.")
    if result.get("is_error"):
        raise CliProviderError(f"Claude Code CLI failed: {result.get('result') or 'unknown error'}")
    text = result.get("result")
    if not isinstance(text, str) or not text.strip():
        raise CliProviderError("Claude Code CLI returned an empty answer.")
    return text, _claude_usage(result.get("usage"))


def parse_codex_events(stdout: str) -> tuple[str, dict[str, Any]]:
    """Final answer and token usage from ``codex exec --json``."""

    messages: list[str] = []
    usage: dict[str, Any] = {}
    for event in _json_lines(stdout):
        kind = event.get("type")
        if kind == "item.completed":
            item = event.get("item") or {}
            if item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                messages.append(item["text"])
        elif kind == "turn.completed":
            usage = _codex_usage(event.get("usage"))
        elif kind == "turn.failed":
            error = event.get("error") or {}
            raise CliProviderError(f"Codex CLI failed: {error.get('message') or 'turn failed'}")
        elif kind == "error":
            raise CliProviderError(f"Codex CLI failed: {_codex_error_text(event)}")
    if not messages or not messages[-1].strip():
        raise CliProviderError("Codex CLI returned an empty answer.")
    return messages[-1], usage


def _codex_error_text(event: dict[str, Any]) -> str:
    message = event.get("message") or event.get("error") or "unknown error"
    if isinstance(message, str):
        try:  # Codex nests the provider's JSON error body in the message.
            nested = json.loads(message)
            message = (nested.get("error") or {}).get("message") or message
        except (json.JSONDecodeError, AttributeError):
            pass
    return str(message)


def _failure_text(provider: str, stdout: str, stderr: str, returncode: int) -> str:
    try:
        if provider == "ClaudeCodeCLI":
            parse_claude_result(stdout)
        else:
            parse_codex_events(stdout)
    except CliProviderError as error:
        if "empty answer" not in str(error) and "no result" not in str(error):
            return str(error)
    tail = (stderr or stdout).strip().splitlines()[-3:]
    detail = " ".join(tail) if tail else f"exit code {returncode}"
    return f"{_DISPLAY[provider]} failed: {detail[:500]}"


# ---------------------------------------------------------------------------
# Public calls
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CliAnswer:
    text: str
    usage: dict[str, Any]


def _run(
    provider: str, *, model: str, system_prompt: str, user_prompt: str, timeout_seconds: float
) -> CliAnswer:
    executable = _require_executable(provider)
    with tempfile.TemporaryDirectory(prefix="wcfi-cli-") as workdir:
        if provider == "ClaudeCodeCLI":
            command = _claude_command(
                executable, model=model, system_prompt=system_prompt, stream=False
            )
            prompt = user_prompt
        else:
            command = _codex_command(executable, model=model, workdir=workdir)
            prompt = _codex_prompt(system_prompt, user_prompt)
        try:
            completed = subprocess.run(
                command,
                input=prompt,
                capture_output=True,
                text=True,
                cwd=workdir,
                env=_child_env(executable),
                timeout=_timeout(timeout_seconds),
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise CliProviderError(
                f"{_DISPLAY[provider]} did not answer within {_timeout(timeout_seconds):.0f}s."
            ) from error
    if completed.returncode != 0:
        raise CliProviderError(
            _failure_text(provider, completed.stdout, completed.stderr, completed.returncode)
        )
    if provider == "ClaudeCodeCLI":
        text, usage = parse_claude_result(completed.stdout)
    else:
        text, usage = parse_codex_events(completed.stdout)
    return CliAnswer(text=text, usage=usage)


def cli_complete_json(
    *,
    provider: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    timeout_seconds: float,
):
    """One JSON answer from a CLI provider, as an :class:`LLMResult`."""

    from wecanfindintern.llm.gateway import LLMError, LLMResult

    try:
        answer = _run(
            provider,
            model=model,
            system_prompt=system_prompt + JSON_ONLY_INSTRUCTION,
            user_prompt=user_prompt,
            timeout_seconds=timeout_seconds,
        )
    except CliProviderError as error:
        raise LLMError(provider, str(error), model=model or None) from error
    try:
        data = parse_json(answer.text)
    except ValueError as error:
        raise LLMError(provider, f"invalid JSON response: {error}", model=model or None) from error
    return LLMResult(data=data, usage=answer.usage, provider=provider, model=model or "default")


def cli_stream_text(
    *,
    provider: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    timeout_seconds: float,
) -> Iterator[str]:
    """Yield text as the CLI produces it.

    Claude Code streams token deltas. Codex emits each agent message whole, so
    its answer arrives in one piece.
    """

    executable = _require_executable(provider)
    workdir = tempfile.mkdtemp(prefix="wcfi-cli-")
    if provider == "ClaudeCodeCLI":
        command = _claude_command(executable, model=model, system_prompt=system_prompt, stream=True)
        prompt = user_prompt
    else:
        command = _codex_command(executable, model=model, workdir=workdir)
        prompt = _codex_prompt(system_prompt, user_prompt)
    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=workdir,
        env=_child_env(executable),
    )
    timed_out = threading.Event()

    def kill_on_timeout() -> None:
        timed_out.set()
        process.kill()

    timer = threading.Timer(_timeout(timeout_seconds), kill_on_timeout)
    timer.daemon = True
    timer.start()
    stderr_chunks: list[str] = []
    stderr_reader = threading.Thread(
        target=lambda: stderr_chunks.append(process.stderr.read() if process.stderr else ""),
        daemon=True,
    )
    stderr_reader.start()
    produced = False
    raw_lines: list[str] = []
    try:
        assert process.stdin is not None and process.stdout is not None
        process.stdin.write(prompt)
        process.stdin.close()
        for line in process.stdout:
            raw_lines.append(line)
            for piece in _stream_pieces(provider, line):
                produced = True
                yield piece
        process.wait()
        stderr_reader.join(timeout=1)
        if timed_out.is_set():
            raise CliProviderError(
                f"{_DISPLAY[provider]} did not answer within {_timeout(timeout_seconds):.0f}s."
            )
        if process.returncode != 0 or not produced:
            stdout = "".join(raw_lines)
            if process.returncode == 0:
                # Exit 0 without streamed text: surface the CLI's own error, if any.
                if provider == "ClaudeCodeCLI":
                    text, _ = parse_claude_result(stdout)
                else:
                    text, _ = parse_codex_events(stdout)
                yield text
                return
            raise CliProviderError(
                _failure_text(provider, stdout, "".join(stderr_chunks), process.returncode)
            )
    finally:
        timer.cancel()
        if process.poll() is None:
            process.kill()
            process.wait()
        shutil.rmtree(workdir, ignore_errors=True)


def _stream_pieces(provider: str, line: str) -> Iterator[str]:
    for event in _json_lines(line):
        if provider == "ClaudeCodeCLI":
            if event.get("type") != "stream_event":
                continue
            inner = event.get("event") or {}
            delta = inner.get("delta") or {}
            if inner.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
                text = delta.get("text")
                if text:
                    yield text
        else:
            kind = event.get("type")
            if kind == "item.completed":
                item = event.get("item") or {}
                if item.get("type") == "agent_message" and item.get("text"):
                    yield item["text"]
            elif kind == "turn.failed":
                error = event.get("error") or {}
                raise CliProviderError(
                    f"Codex CLI failed: {error.get('message') or 'turn failed'}"
                )
            elif kind == "error":
                raise CliProviderError(f"Codex CLI failed: {_codex_error_text(event)}")


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CliStatus:
    provider: str
    installed: bool
    path: str | None
    version: str | None
    logged_in: bool | None
    detail: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "installed": self.installed,
            "path": self.path,
            "version": self.version,
            "logged_in": self.logged_in,
            "detail": self.detail,
        }


def _quick(command: list[str], executable: str) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            env=_child_env(executable),
            timeout=STATUS_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def cli_status(provider: str) -> CliStatus:
    """Whether the CLI is installed and signed in; never raises."""

    executable = resolve_executable(provider)
    if executable is None:
        return CliStatus(provider, False, None, None, None, f"{_DISPLAY[provider]} not found.")
    version_run = _quick([executable, "--version"], executable)
    version_text = version_run.stdout.strip() if version_run else ""
    version = version_text.splitlines()[0] if version_text else None
    logged_in: bool | None = None
    detail: str | None = None
    if provider == "ClaudeCodeCLI":
        auth = _quick([executable, "auth", "status"], executable)
        if auth is not None and auth.stdout.strip():
            try:
                logged_in = bool(json.loads(auth.stdout).get("loggedIn"))
            except (json.JSONDecodeError, AttributeError):
                logged_in = None
        if logged_in is False:
            detail = "Run `claude auth login` in a terminal."
    else:
        auth = _quick([executable, "login", "status"], executable)
        if auth is not None:
            logged_in = auth.returncode == 0
            auth_text = (auth.stdout or auth.stderr).strip()
            detail = auth_text.splitlines()[0] if auth_text else None
            if not logged_in:
                detail = "Run `codex login` in a terminal."
    return CliStatus(provider, True, executable, version, logged_in, detail)
