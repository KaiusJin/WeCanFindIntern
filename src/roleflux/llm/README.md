# llm

One entry point for every AI feature.

- Providers (`providers.py`)
  - API-key providers: Gemini, OpenAI, DeepSeek, GLM, Qwen.
  - Local Ollama: no key. The base URL may be given with or without `/v1`.
  - Local CLI providers: `CodexCLI` and `ClaudeCodeCLI`. No key; they use the user's own CLI login.
    A blank model name means the model configured in the CLI itself.
- `gateway.py`
  - `complete_json` — one JSON response with timeout, retries, and token usage.
    Only network, timeout, rate-limit and 5xx errors are retried.
  - `stream_text` — streamed text. Every provider failure is raised as `LLMError`.
  - API keys come only from the request (the Settings page). Environment variables set
    provider base URLs (`DEEPSEEK_API_BASE`, `GLM_API_BASE`, `QWEN_API_BASE`, `OLLAMA_API_BASE`), not keys.
- `cli_providers.py` — runs `codex exec` / `claude -p` as a subprocess.
  - The prompt goes in on stdin; the CLI runs in an empty temporary folder with tools off
    (Claude) or a read-only sandbox (Codex), keeps no session, and is killed on timeout (at least 120 s).
  - Claude streams token deltas; Codex returns each message whole.
  - The executable is found through `ROLEFLUX_CODEX_PATH` / `ROLEFLUX_CLAUDE_PATH`, then `PATH`,
    then common install folders, since a desktop app started from the Finder has a short `PATH`.
  - CLIs give no embeddings; embeddings stay in `recommendations/embeddings.py`.
- `api.py` — `GET /api/v1/llm/cli-status`: whether each CLI is installed and signed in.
- `streaming.py` — runs a blocking provider stream on a thread and yields chunks asynchronously.
- `json_utils.py` — pulls JSON out of model text (fences, prose, partial arrays).
- `cache.py` — caches responses in `catalog.sqlite3` by provider, model, and prompt hash.
  Rows expire after `LLM_CACHE_TTL` days.
- `config.py` — `LlmConfig` and `LlmRequestMixin`, the shared provider fields for request bodies.
