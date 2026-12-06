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
