// Saved AI settings. Secrets live in the OS credential store on desktop and in
// localStorage in a plain browser; everything else lives in localStorage.
import { desktopBridge } from "../../shared/lib/desktop";
import { activeTab, navigate, type TabId } from "../../shared/lib/navigation";
import { createStore } from "../../shared/lib/store";
import { showSystemFault, showToast } from "../../shared/ui/feedback";
import { getCliStatus, putEmbeddingConfig, startCliLogin, warmUpModel } from "./api";
import {
  aiConfigProblem, CLI_TEXT, DEFAULT_SETTINGS, effectiveAiConfig, isCliProvider, secretValues, SECRET_FIELDS, withoutSecrets,
  type AiConfig, type CliProvider, type AiSettings, type SecretField, type SettingsField,
} from "./model";

const SETTINGS_STORAGE_KEY = "roleflux_ai_settings_v3";

function secureBridge() {
  const desktop = desktopBridge();
  return desktop?.getAiSecrets && desktop?.setAiSecrets
    ? { getAiSecrets: desktop.getAiSecrets, setAiSecrets: desktop.setAiSecrets }
    : null;
}

export const savedSettings = createStore<AiSettings>({ ...DEFAULT_SETTINGS });

/** A field the user must fix, and the tab to return to once settings are saved. */
export type SettingsAttention = { field: SettingsField; message: string; resumeTab: TabId | null; id: number };
export const settingsAttention = createStore<SettingsAttention | null>(null);
let attentionId = 0;

export async function loadSettings(): Promise<void> {
  const settings: AiSettings = { ...DEFAULT_SETTINGS };
  let parsed: Partial<AiSettings> | null = null;
  try {
    const saved = localStorage.getItem(SETTINGS_STORAGE_KEY);
    if (saved) {
      parsed = JSON.parse(saved);
      Object.assign(settings, parsed);
    }
  } catch (error) {
    void showSystemFault(error, { title: "Saved AI settings could not be read", guidance: "Save your AI settings again to replace the invalid browser data." });
  }

  const desktop = secureBridge();
  if (desktop) {
    try {
      const secure = await desktop.getAiSecrets();
      const migrated = Object.fromEntries(SECRET_FIELDS.map((field) => [field, secure[field] || parsed?.[field] || ""])) as Record<SecretField, string>;
      Object.assign(settings, migrated);
      if (SECRET_FIELDS.some((field) => parsed?.[field])) {
        await desktop.setAiSecrets(migrated);
        localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(withoutSecrets(settings)));
      }
    } catch (error) {
      void showSystemFault(error, {
        title: "Secure AI keys could not be read",
        guidance: "Check that the operating-system credential store is available, then restart the app.",
      });
    }
  }

  savedSettings.set(settings);
  await applyEmbeddingConfig(settings);
  void prepareSelectedModel(settings);
}

/**
 * Get only the selected chat model ready: load a local Ollama model, or offer
 * to sign in to a CLI that is not signed in. Nothing else is started.
 */
async function prepareSelectedModel(settings: AiSettings): Promise<void> {
  const config = effectiveAiConfig(settings);
  if (config.provider === "Ollama" && config.model_name) {
    await warmUpModel(config).catch((error) => console.warn("Model warm-up failed:", error));
    return;
  }
  if (!isCliProvider(config.provider)) return;
  const provider = config.provider;
  const status = await getCliStatus().then((all) => all[provider]).catch(() => null);
  if (!status?.installed || status.logged_in !== false) return;
  showToast(`Sign in to ${CLI_TEXT[provider].name} to use it for AI features.`, {
    title: `${CLI_TEXT[provider].name} is not signed in`,
    action: { label: "Sign in", onClick: () => void signInToCli(provider) },
  });
}

const SIGN_IN_POLL_MS = 2000;
const SIGN_IN_TIMEOUT_MS = 5 * 60 * 1000;

/** Open the CLI's sign-in in a terminal and wait until it reports signed in. */
export async function signInToCli(provider: CliProvider): Promise<boolean> {
  try {
    await startCliLogin(provider);
  } catch (error) {
    showToast(error, { title: "Sign-in could not start", variant: "error" });
    return false;
  }
  const deadline = Date.now() + SIGN_IN_TIMEOUT_MS;
  while (Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, SIGN_IN_POLL_MS));
    const status = await getCliStatus().then((all) => all[provider]).catch(() => null);
    if (status?.logged_in) {
      showToast(`${CLI_TEXT[provider].name} is signed in.`, { variant: "success" });
      return true;
    }
  }
  return false;
}

/** Tell the backend which embedding model to use. */
async function applyEmbeddingConfig(settings: AiSettings, { showError = false } = {}): Promise<boolean> {
  const config = effectiveAiConfig(settings);
  if (!config.embedding_provider || !config.embedding_model) {
    if (showError) requestAttention("setting-embedding-model", "Enter the embedding model name.");
    return false;
  }
  try {
    await putEmbeddingConfig({
      provider: config.embedding_provider,
      model: config.embedding_model,
      dimensions: config.embedding_dimensions ?? 768,
      api_key: config.embedding_api_key ?? null,
      api_base: config.embedding_api_base || "",
    });
    return true;
  } catch (error) {
    if (showError) showToast(error, { title: "Embedding settings could not be applied", variant: "error" });
    else console.warn("Embedding settings could not be applied:", error);
    return false;
  }
}

/** Persist settings; returns whether both storage and the backend accepted them. */
export async function saveSettings(next: AiSettings): Promise<boolean> {
  const desktop = secureBridge();
  try {
    if (desktop) {
      await desktop.setAiSecrets(secretValues(next));
      localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(withoutSecrets(next)));
    } else {
      localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(next));
    }
    savedSettings.set(next);
  } catch (error) {
    showToast(error, { title: "AI settings could not be saved", variant: "error" });
    return false;
  }
  if (!await applyEmbeddingConfig(next, { showError: true })) return false;
  void prepareSelectedModel(next);
  return true;
}

/** Open Settings on the field that needs fixing, remembering where the user came from. */
export function requestAttention(field: SettingsField, message: string): void {
  const current = activeTab.get();
  const previous = settingsAttention.get();
  const resumeTab = current !== "tab-settings" ? current : previous?.resumeTab ?? null;
  settingsAttention.set({ field, message, resumeTab, id: ++attentionId });
  navigate("tab-settings");
}

/** The saved AI configuration, or throws with the field that needs attention. */
export function validateAiConfig(): AiConfig {
  const config = effectiveAiConfig(savedSettings.get());
  const problem = aiConfigProblem(config);
  if (problem) throw Object.assign(new Error(problem.message), { field: problem.field });
  return config;
}

/** The saved AI configuration, or null after sending the user to Settings to fix it. */
export function requireAiConfig(): AiConfig | null {
  const config = effectiveAiConfig(savedSettings.get());
  const problem = aiConfigProblem(config);
  if (!problem) return config;
  requestAttention(problem.field, problem.message);
  return null;
}
