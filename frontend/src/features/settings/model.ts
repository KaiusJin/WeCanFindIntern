// AI provider settings: what the user chose and how it becomes a request config.

export const PROVIDER_KEY_FIELDS = {
  DeepSeek: "deepseekKey",
  Gemini: "geminiKey",
  OpenAI: "openaiKey",
  GLM: "glmKey",
  Qwen: "qwenKey",
} as const;

export type SecretField = (typeof PROVIDER_KEY_FIELDS)[keyof typeof PROVIDER_KEY_FIELDS];
export const SECRET_FIELDS = Object.values(PROVIDER_KEY_FIELDS) as SecretField[];

export type AiSettings = Record<SecretField, string> & {
  selectedModel: string;
  ollamaModel: string;
  ollamaBaseUrl: string;
  embeddingProvider: string;
  embeddingModel: string;
  embeddingDimensions: number;
  embeddingBaseUrl: string;
};

export const DEFAULT_SETTINGS: AiSettings = {
  selectedModel: "Gemini:gemini-3.7-flash",
  deepseekKey: "",
  geminiKey: "",
  openaiKey: "",
  glmKey: "",
  qwenKey: "",
  ollamaModel: "",
  ollamaBaseUrl: "",
  embeddingProvider: "Ollama",
  embeddingModel: "qwen3-embedding:0.6b",
  embeddingDimensions: 768,
  embeddingBaseUrl: "http://localhost:11434",
};

export type AiConfig = {
  provider: string | null;
  model_name: string | null;
  api_key: string | null;
  api_base?: string | null;
  embedding_provider?: string;
  embedding_model?: string | null;
  embedding_dimensions?: number;
  embedding_api_key?: string | null;
  embedding_api_base?: string | null;
};

/** Settings field ids, used to point the user at the field that needs attention. */
export type SettingsField =
  | "setting-selected-model" | "setting-api-key" | "setting-ollama-model" | "setting-ollama-base-url"
  | "setting-embedding-provider" | "setting-embedding-model" | "setting-embedding-dimensions" | "setting-embedding-base-url";

export function splitModelValue(value: string): [string, string] {
  const index = value.indexOf(":");
  return index === -1 ? [value, ""] : [value.slice(0, index), value.slice(index + 1)];
}

export function keyFieldFor(provider: string): SecretField | undefined {
  return (PROVIDER_KEY_FIELDS as Record<string, SecretField>)[provider];
}

export function secretValues(settings: AiSettings): Record<SecretField, string> {
  return Object.fromEntries(SECRET_FIELDS.map((field) => [field, settings[field] || ""])) as Record<SecretField, string>;
}

export function withoutSecrets(settings: AiSettings): Partial<AiSettings> {
  const result: Partial<AiSettings> = { ...settings };
  SECRET_FIELDS.forEach((field) => { delete result[field]; });
  return result;
}

export function effectiveAiConfig(settings: AiSettings): AiConfig {
  if (!settings.selectedModel) return { provider: null, model_name: null, api_key: null };
  const [provider, modelFromValue] = splitModelValue(settings.selectedModel);
  let modelName = modelFromValue;
  const keyField = keyFieldFor(provider);
  const apiKey = keyField ? settings[keyField] || null : null;
  let apiBase: string | null = null;
  if (provider === "Ollama") {
    modelName = settings.ollamaModel || "";
    apiBase = settings.ollamaBaseUrl || null;
  }
  const embeddingProvider = settings.embeddingProvider || "Ollama";
  const embeddingKeys: Record<string, string | null> = {
    OpenAI: settings.openaiKey || null,
    Gemini: settings.geminiKey || null,
    Ollama: null,
  };
  return {
    provider: provider || null,
    model_name: modelName || null,
    api_key: apiKey,
    api_base: apiBase,
    embedding_provider: embeddingProvider,
    embedding_model: settings.embeddingModel || null,
    embedding_dimensions: Number(settings.embeddingDimensions || 768),
    embedding_api_key: embeddingKeys[embeddingProvider] || null,
    embedding_api_base: settings.embeddingBaseUrl || null,
  };
}

/** The first problem that stops AI features from running, or null. */
export function aiConfigProblem(config: AiConfig): { field: SettingsField; message: string } | null {
  if (!config.provider || (!config.model_name && config.provider !== "Ollama")) {
    return { field: "setting-selected-model", message: "Choose an AI model." };
  }
  if (!config.model_name) return { field: "setting-ollama-model", message: "Enter the name of your local Ollama model." };
  if (!config.api_key && config.provider !== "Ollama") {
    return { field: "setting-api-key", message: "Enter your " + config.provider + " API key." };
  }
  return null;
}

export const EMBEDDING_DEFAULTS: Record<string, { model: string; base: string }> = {
  Ollama: { model: "qwen3-embedding:0.6b", base: "http://localhost:11434" },
  Gemini: { model: "gemini-embedding-001", base: "" },
  OpenAI: { model: "text-embedding-3-small", base: "" },
};

export const MODEL_GROUPS: { label: string; options: [string, string][] }[] = [
  { label: "Google Gemini", options: [
    ["Gemini:gemini-3.7-flash", "Gemini 3.7 Flash"],
    ["Gemini:gemini-3.6-flash", "Gemini 3.6 Flash"],
    ["Gemini:gemini-3.5-flash", "Gemini 3.5 Flash"],
    ["Gemini:gemini-3.5-flash-lite", "Gemini 3.5 Flash Lite"],
  ] },
  { label: "DeepSeek", options: [
    ["DeepSeek:deepseek-v4-pro", "DeepSeek V4 Pro"],
    ["DeepSeek:deepseek-v4-flash", "DeepSeek V4 Flash"],
  ] },
  { label: "Qwen", options: [
    ["Qwen:qwen3-max", "Qwen3 Max"],
    ["Qwen:qwen3-plus", "Qwen3 Plus"],
    ["Qwen:qwen3-flash", "Qwen3 Flash"],
  ] },
  { label: "GLM", options: [
    ["GLM:glm-5.3-flash", "GLM 5.3 Flash"],
    ["GLM:glm-5.3", "GLM 5.3"],
    ["GLM:glm-5.2", "GLM 5.2"],
  ] },
  { label: "ChatGPT", options: [
    ["OpenAI:gpt-5.6-sol", "GPT 5.6 Sol"],
    ["OpenAI:gpt-5.6-terra", "GPT 5.6 Terra"],
    ["OpenAI:gpt-5.6-luna", "GPT 5.6 Luna"],
    ["OpenAI:gpt-5.5", "GPT 5.5"],
    ["OpenAI:gpt-5.4-mini", "GPT 5.4 Mini"],
  ] },
  { label: "Ollama (Local)", options: [["Ollama:", "Ollama (Local) — custom"]] },
];

export const EMBEDDING_PROVIDERS: [string, string][] = [
  ["Ollama", "Ollama (Local)"],
  ["Gemini", "Google Gemini"],
  ["OpenAI", "OpenAI"],
];

export const KEY_FIELD_TEXT: Record<string, { label: string; placeholder: string }> = {
  DeepSeek: { label: "DeepSeek API Key", placeholder: "Enter your DeepSeek API key (sk-...)" },
  OpenAI: { label: "OpenAI API Key", placeholder: "Enter your OpenAI API key (sk-...)" },
  GLM: { label: "GLM API Key", placeholder: "Enter your GLM API key" },
  Qwen: { label: "Qwen API Key", placeholder: "Enter your Qwen API key (sk-...)" },
  Ollama: { label: "No API Key Needed", placeholder: "Local Ollama — no API key" },
  Gemini: { label: "Gemini API Key", placeholder: "Enter your Gemini API key (AIzaSy...)" },
};
