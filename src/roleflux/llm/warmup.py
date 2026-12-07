"""Get the providers the user selected ready ahead of the first request.

Only what is selected is touched: a local Ollama is started and its chat or
embedding model loaded; CLI providers need no warm-up (they start in well under
a second), only a sign-in, which ``open_cli_login`` opens in a terminal.
"""

from __future__ import annotations

import logging
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx

from roleflux.llm.cli_providers import resolve_executable
from roleflux.llm.embeddings import ensure_local_ollama

logger = logging.getLogger(__name__)

KEEP_ALIVE = "30m"
_LOGIN_ARGS = {"CodexCLI": ["login"], "ClaudeCodeCLI": ["auth", "login"]}


def _ollama_base(value: str | None) -> str:
    base = (value or os.environ.get("OLLAMA_API_BASE") or "http://localhost:11434").rstrip("/")
    return base[:-3] if base.endswith("/v1") else base


def warm_ollama(model: str, *, api_base: str | None = None, embedding: bool = False) -> bool:
    """Start a local Ollama if needed and load ``model`` into memory. Never raises."""

    base = _ollama_base(api_base)
    if not model or not ensure_local_ollama(base):
        return False
    path, payload = (
        ("/api/embed", {"model": model, "input": [], "keep_alive": KEEP_ALIVE})
        if embedding
        else ("/api/generate", {"model": model, "keep_alive": KEEP_ALIVE})
    )
    try:
        response = httpx.post(f"{base}{path}", json=payload, timeout=180.0)
        response.raise_for_status()
    except httpx.HTTPError as error:
        logger.warning("Could not preload Ollama model %s: %s", model, error)
        return False
    logger.info("Ollama model %s is loaded", model)
    return True


def open_cli_login(provider: str) -> None:
    """Open a terminal window that runs the provider's sign-in command."""

    if provider not in _LOGIN_ARGS:
        raise ValueError(f"Unknown CLI provider: {provider}")
    executable = resolve_executable(provider)
    if executable is None:
        raise FileNotFoundError(f"{provider} is not installed.")
    command = [executable, *_LOGIN_ARGS[provider]]
    if sys.platform == "darwin":
        script = Path(tempfile.mkdtemp(prefix="roleflux-login-")) / "sign-in.command"
        script.write_text(
            "#!/bin/zsh -l\n"
            f"{shlex.join(command)}\n"
            'echo; echo "You can close this window and return to RoleFlux."\n',
            encoding="utf-8",
        )
        script.chmod(0o700)
        subprocess.Popen(["open", "-a", "Terminal", str(script)])  # noqa: S603, S607
    elif sys.platform == "win32":
        subprocess.Popen(  # noqa: S603
            ["cmd", "/c", "start", "Sign in", "cmd", "/k", *command],
            creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
        )
    else:
        terminal = next(
            (
                found
                for name in ("x-terminal-emulator", "gnome-terminal", "konsole", "xterm")
                if (found := shutil.which(name))
            ),
            None,
        )
        if terminal is None:
            raise FileNotFoundError("No terminal application was found.")
        subprocess.Popen([terminal, "-e", shlex.join(command)])  # noqa: S603
