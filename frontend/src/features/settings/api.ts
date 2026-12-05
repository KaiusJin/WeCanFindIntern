import { sendJson } from "../../shared/lib/http";

export type EmbeddingConfig = { provider: string; model: string; dimensions: number; api_key: string | null; api_base: string };

export function putEmbeddingConfig(config: EmbeddingConfig): Promise<unknown> {
  return sendJson("/api/v1/agent/embedding-config", "PUT", config, { failure: "Embedding configuration could not be applied." });
}
