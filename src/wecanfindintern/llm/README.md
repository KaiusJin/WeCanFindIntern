# llm

One entry point for every AI feature.

- Providers: Gemini, OpenAI, DeepSeek, GLM, Qwen, and local Ollama (`providers.py`).
- `gateway.py`
  - `complete_json` — one JSON response with timeout, retries, and token usage.
  - `stream_text` — streamed text.
  - API keys come from the request, then from environment variables.
- `streaming.py` — runs a blocking provider stream on a thread and yields chunks asynchronously.
- `json_utils.py` — pulls JSON out of model text (fences, prose, partial arrays).
- `cache.py` — caches responses in `catalog.sqlite3` by provider, model, and prompt hash.
  Rows expire after `LLM_CACHE_TTL` days.
- `config.py` — `LlmConfig` and `LlmRequestMixin`, the shared provider fields for request bodies.
