import { getJson, sendJson } from "../../shared/lib/http";

export type EmbeddingConfig = { provider: string; model: string; dimensions: number; api_key: string | null; api_base: string };

export function putEmbeddingConfig(config: EmbeddingConfig): Promise<unknown> {
  return sendJson("/api/v1/agent/embedding-config", "PUT", config, { failure: "Embedding configuration could not be applied." });
}

export type CliStatus = {
  provider: string;
  installed: boolean;
  path: string | null;
  version: string | null;
  logged_in: boolean | null;
  detail: string | null;
};

export function getCliStatus(): Promise<Record<string, CliStatus>> {
  return getJson("/api/v1/llm/cli-status", { failure: "CLI status could not be checked." });
}

export type EmbeddingStatus = {
  state: "not_configured" | "indexing" | "ready" | "error" | "unavailable";
  provider?: string | null;
  model?: string | null;
  dimensions?: number | null;
  documents?: number;
  queued?: number;
  embedded?: number;
  last_error?: string | null;
  last_embedded_at?: string | null;
};

export function getEmbeddingStatus(signal?: AbortSignal): Promise<EmbeddingStatus> {
  return getJson("/api/v1/agent/embedding-status", { failure: "Indexing status could not be loaded.", signal });
}

/** Open a terminal that runs the CLI's own sign-in command. */
export function startCliLogin(provider: string): Promise<unknown> {
  return sendJson("/api/v1/llm/cli-login", "POST", { provider }, { failure: "The sign-in window could not be opened." });
}

/** Load the selected local chat model ahead of the first message (Ollama only). */
export function warmUpModel(config: { provider: string | null; model_name: string | null; api_base?: string | null }): Promise<unknown> {
  return sendJson("/api/v1/llm/warmup", "POST", config, { failure: "The model could not be prepared." });
}
