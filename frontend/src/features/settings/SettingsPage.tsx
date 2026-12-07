import { GlassButton, GlassInput, GlassNav, GlassSlider } from "@zakisheriff/liquid-glass";
import { useEffect, useState } from "react";
import { useActionFeedback } from "../../shared/hooks/useActionFeedback";
import { navigate, useTabLeave } from "../../shared/lib/navigation";
import { useStore } from "../../shared/lib/store";
import { Icon } from "../../shared/ui/Icon";
import { SelectMenu, type Choice } from "../../shared/ui/SelectMenu";
import { revealField, useFieldErrors } from "../../shared/ui/fieldErrors";
import { handleGlassMenuKey } from "../../shared/ui/glass-menu-keyboard";
import { PreferencesPanel } from "../feedback";
import { AppearanceControl } from "./components/AppearanceControl";
import { EmbeddingStatusPanel } from "./components/EmbeddingStatus";
import { confirmDecision } from "../../shared/ui/feedback";
import { getCliStatus, getEmbeddingStatus, type CliStatus } from "./api";
import {
  CLI_MODEL_FIELDS, CLI_TEXT, EMBEDDING_DEFAULTS, EMBEDDING_PROVIDERS, isCliProvider, isKeyless, KEY_FIELD_TEXT, keyFieldFor,
  MODEL_GROUPS, splitModelValue, type AiSettings, type CliProvider, type SettingsField,
} from "./model";
import { saveSettings, savedSettings, settingsAttention, signInToCli } from "./store";

const sections = [
  { label: "AI model", icon: <Icon name="sparkles" /> },
  { label: "Embeddings", icon: <Icon name="layers" /> },
];
const EMBEDDING_FIELDS: SettingsField[] = ["setting-embedding-provider", "setting-embedding-model", "setting-embedding-dimensions", "setting-embedding-base-url"];
const modelChoices: Choice[] = MODEL_GROUPS.flatMap((group) => group.options.map(([value, label]) => ({ value, label })));
const embeddingChoices: Choice[] = EMBEDDING_PROVIDERS.map(([value, label]) => ({ value, label }));

/** Form values; dimensions stay text while the user types. */
type Draft = Omit<AiSettings, "embeddingDimensions"> & { embeddingDimensions: string };

function draftFrom(settings: AiSettings): Draft {
  return { ...settings, embeddingDimensions: String(settings.embeddingDimensions || 768) };
}

function validUrl(value: string): boolean {
  try {
    const { protocol } = new URL(value);
    return protocol === "http:" || protocol === "https:";
  } catch {
    return false;
  }
}

/** Installed / signed-in state of the selected CLI, with a sign-in button when needed. */
function CliStatusLine({ provider }: { provider: CliProvider }) {
  const [status, setStatus] = useState<CliStatus | null | "error">(null);
  const [signingIn, setSigningIn] = useState(false);
  const [checks, setChecks] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setStatus(null);
    getCliStatus()
      .then((all) => { if (!cancelled) setStatus(all[provider] ?? "error"); })
      .catch(() => { if (!cancelled) setStatus("error"); });
    return () => { cancelled = true; };
  }, [provider, checks]);
  const text = CLI_TEXT[provider];
  async function signIn() {
    setSigningIn(true);
    await signInToCli(provider);
    setSigningIn(false);
    setChecks((value) => value + 1);
  }
  let message: string;
  if (status === null) message = `Checking ${text.name}…`;
  else if (status === "error") message = `${text.name} status could not be checked.`;
  else if (!status.installed) message = `${text.name} is not installed.`;
  else if (status.logged_in === false) message = signingIn ? "Finish signing in in the terminal window…" : `${text.name} is not signed in.`;
  else message = `${text.name} is ready.`;
  return (
    <p className="field-hint settings-cli-status" id="setting-cli-status" aria-live="polite">
      {message}
      {status !== null && status !== "error" && status.installed && status.logged_in === false && !signingIn && (
        <button type="button" className="settings-cli-signin" onClick={() => void signIn()}>Sign in</button>
      )}
    </p>
  );
}

function AiConfiguration() {
  const saved = useStore(savedSettings);
  const attention = useStore(settingsAttention);
  const [draft, setDraft] = useState<Draft>(() => draftFrom(saved));
  const [section, setSection] = useState(0);
  const [keyVisible, setKeyVisible] = useState(false);
  const errors = useFieldErrors<SettingsField>();
  const feedback = useActionFeedback("Save settings");

  // Saved settings load asynchronously at startup; show them once they arrive.
  useEffect(() => setDraft(draftFrom(saved)), [saved]);

  // Another feature found a setting it cannot run without.
  useEffect(() => {
    if (!attention) return;
    setDraft(draftFrom(savedSettings.get()));
    setSection(EMBEDDING_FIELDS.includes(attention.field) ? 1 : 0);
    errors.set(attention.field, attention.message);
    revealField(attention.field === "setting-selected-model" ? "setting-selected-model-menu" : attention.field);
  }, [attention]);

  useTabLeave("tab-settings", () => {
    // Unsaved edits are dropped when the user leaves Settings.
    setDraft(draftFrom(savedSettings.get()));
    settingsAttention.set(null);
    setKeyVisible(false);
    errors.clearAll();
  });

  const [provider] = splitModelValue(draft.selectedModel);
  const keyField = keyFieldFor(provider);
  const keyText = KEY_FIELD_TEXT[provider] ?? { label: "API Key", placeholder: "Enter your API key" };
  const ollama = provider === "Ollama";
  const cli = isCliProvider(provider) ? provider : null;
  const keyless = isKeyless(provider);

  function update(patch: Partial<Draft>, ...fields: SettingsField[]) {
    setDraft((current) => ({ ...current, ...patch }));
    fields.forEach(errors.clear);
    feedback.reset();
  }

  function fail(field: SettingsField, message: string) {
    setSection(EMBEDDING_FIELDS.includes(field) ? 1 : 0);
    errors.set(field, message);
    revealField(field);
    return false;
  }

  function validate(): boolean {
    if (!draft.embeddingModel.trim()) return fail("setting-embedding-model", "Enter the embedding model name.");
    const dimensions = Number(draft.embeddingDimensions);
    if (!Number.isInteger(dimensions) || dimensions < 1 || dimensions > 4096) {
      return fail("setting-embedding-dimensions", "Enter a whole number from 1 to 4096.");
    }
    const urls: [SettingsField, string][] = [["setting-embedding-base-url", draft.embeddingBaseUrl]];
    if (ollama) urls.unshift(["setting-ollama-base-url", draft.ollamaBaseUrl]);
    for (const [field, value] of urls) {
      if (value.trim() && !validUrl(value)) return fail(field, "Enter a complete http:// or https:// address.");
    }
    return true;
  }

  async function save() {
    if (!validate()) return;
    const next: AiSettings = {
      ...savedSettings.get(),
      ...draft,
      ollamaModel: draft.ollamaModel.trim(),
      ollamaBaseUrl: draft.ollamaBaseUrl.trim(),
      codexModel: draft.codexModel.trim(),
      claudeModel: draft.claudeModel.trim(),
      embeddingModel: draft.embeddingModel.trim(),
      embeddingDimensions: Number(draft.embeddingDimensions || 768),
      embeddingBaseUrl: draft.embeddingBaseUrl.trim(),
    };
    if (keyField) next[keyField] = draft[keyField].trim();
    if (!await confirmEmbeddingChange(savedSettings.get(), next)) return;
    const resumeTab = settingsAttention.get()?.resumeTab ?? null;
    const succeeded = await feedback.run(() => saveSettings(next));
    if (succeeded && resumeTab) {
      settingsAttention.set(null);
      navigate(resumeTab);
    }
  }

  return (
    <>
      <GlassNav className="preferences-tabs" aria-label="Settings sections" activeIndex={section} onChange={(next) => {
        // Switching sections drops edits that were not saved.
        setDraft(draftFrom(savedSettings.get()));
        errors.clearAll();
        setSection(next);
      }} items={sections} />
      <div className="preferences-pane" role="tabpanel" aria-label="AI model" hidden={section !== 0}>
        <div className={errors.hostClass("setting-selected-model", "settings-picker")} data-field-control="" onKeyDown={handleGlassMenuKey}
          id="setting-selected-model-menu" tabIndex={-1}>
          <span className="field-label">AI model</span>
          <SelectMenu label="AI model" choices={modelChoices} value={draft.selectedModel} width={268}
            onChange={(value) => update({ selectedModel: value }, "setting-selected-model", "setting-api-key", "setting-ollama-model", "setting-ollama-base-url", "setting-cli-model")} />
        </div>
        {errors.message("setting-selected-model")}
        <div id="setting-api-key-group" style={{ display: keyless ? "none" : undefined }}>
          <label className="field-label" htmlFor="setting-api-key" id="setting-key-label">{keyText.label}</label>
          <GlassInput className={errors.hostClass("setting-api-key", "settings-key-field")} type={keyVisible ? "text" : "password"}
            id="setting-api-key" placeholder={keyText.placeholder} autoComplete="off" disabled={keyless}
            value={keyField ? draft[keyField] : ""} {...errors.field("setting-api-key")}
            onChange={(event) => keyField && update({ [keyField]: event.currentTarget.value }, "setting-api-key")}
            trailing={
              <GlassButton type="button" id="toggle-key-visibility" size="sm" variant="clear"
                title={keyVisible ? "Hide API key" : "Show API key"} aria-label={keyVisible ? "Hide API key" : "Show API key"}
                aria-pressed={keyVisible} icon={<><Icon name="eye" /><Icon name="eye-off" /></>}
                onClick={() => setKeyVisible((visible) => !visible)} />
            } />
          {errors.message("setting-api-key")}
        </div>
        <div id="ollama-config-group" style={{ display: ollama ? undefined : "none" }}>
          <label className="field-label" htmlFor="setting-ollama-model">Ollama model</label>
          <GlassInput id="setting-ollama-model" className={errors.hostClass("setting-ollama-model")} value={draft.ollamaModel}
            placeholder="e.g. llama3.2:3b" autoComplete="off" {...errors.field("setting-ollama-model")}
            onChange={(event) => update({ ollamaModel: event.currentTarget.value }, "setting-ollama-model")} />
          {errors.message("setting-ollama-model")}
          <p className="field-hint">Use the name of a model you’ve pulled locally.</p>
          <label className="field-label" htmlFor="setting-ollama-base-url">Ollama base URL</label>
          <GlassInput id="setting-ollama-base-url" className={errors.hostClass("setting-ollama-base-url")} value={draft.ollamaBaseUrl}
            placeholder="http://localhost:11434" autoComplete="off" {...errors.field("setting-ollama-base-url")}
            onChange={(event) => update({ ollamaBaseUrl: event.currentTarget.value }, "setting-ollama-base-url")} />
          {errors.message("setting-ollama-base-url")}
        </div>
        {cli && (
          <div id="cli-config-group">
            <label className="field-label" htmlFor="setting-cli-model">{CLI_TEXT[cli].name} model (optional)</label>
            <GlassInput id="setting-cli-model" className={errors.hostClass("setting-cli-model")} value={draft[CLI_MODEL_FIELDS[cli]]}
              placeholder={CLI_TEXT[cli].placeholder} autoComplete="off" {...errors.field("setting-cli-model")}
              onChange={(event) => update({ [CLI_MODEL_FIELDS[cli]]: event.currentTarget.value }, "setting-cli-model")} />
            {errors.message("setting-cli-model")}
            <CliStatusLine provider={cli} />
          </div>
        )}
      </div>
      <div className="preferences-pane" role="tabpanel" aria-label="Embeddings" hidden={section !== 1}>
        <div className="settings-picker" data-field-control="" onKeyDown={handleGlassMenuKey} id="setting-embedding-provider-menu" tabIndex={-1}>
          <span className="field-label">Embedding provider</span>
          <SelectMenu label="Embedding provider" choices={embeddingChoices} value={draft.embeddingProvider} width={268}
            onChange={(value) => {
              const defaults = EMBEDDING_DEFAULTS[value];
              update({ embeddingProvider: value, ...(defaults ? { embeddingModel: defaults.model, embeddingBaseUrl: defaults.base } : {}) },
                "setting-embedding-model", "setting-embedding-base-url");
            }} />
        </div>
        <label className="field-label" htmlFor="setting-embedding-model">Embedding model</label>
        <GlassInput id="setting-embedding-model" className={errors.hostClass("setting-embedding-model")} value={draft.embeddingModel}
          autoComplete="off" {...errors.field("setting-embedding-model")}
          onChange={(event) => update({ embeddingModel: event.currentTarget.value }, "setting-embedding-model")} />
        {errors.message("setting-embedding-model")}
        <div className={errors.hostClass("setting-embedding-dimensions", "settings-dimensions")} data-field-control="">
          <label className="field-label" htmlFor="setting-embedding-dimensions">Dimensions</label>
          <input type="number" id="setting-embedding-dimensions" min="1" max="4096" step="1" value={draft.embeddingDimensions}
            {...errors.field("setting-embedding-dimensions")}
            onChange={(event) => update({ embeddingDimensions: event.currentTarget.value }, "setting-embedding-dimensions")} />
          <GlassSlider min={128} max={4096} step={128} tint="var(--accent)" aria-label="Embedding dimensions"
            value={Math.min(4096, Math.max(128, Number(draft.embeddingDimensions) || 128))}
            onChange={(next) => update({ embeddingDimensions: String(next) }, "setting-embedding-dimensions")} />
        </div>
        {errors.message("setting-embedding-dimensions")}
        <label className="field-label" htmlFor="setting-embedding-base-url">Embedding base URL (optional)</label>
        <GlassInput id="setting-embedding-base-url" className={errors.hostClass("setting-embedding-base-url")} value={draft.embeddingBaseUrl}
          autoComplete="off" {...errors.field("setting-embedding-base-url")}
          onChange={(event) => update({ embeddingBaseUrl: event.currentTarget.value }, "setting-embedding-base-url")} />
        {errors.message("setting-embedding-base-url")}
        <EmbeddingStatusPanel active={section === 1} />
      </div>
      <footer className="preferences-footer">
        <GlassButton id="btn-save-settings" variant="tinted-filled" tint="var(--accent)" size="sm" icon={<Icon name="check" />}
          {...feedback.buttonProps} onClick={() => void save()}>
          <span aria-live="polite" aria-atomic="true">{feedback.text}</span>
        </GlassButton>
      </footer>
    </>
  );
}

/** Changing the embedding model re-embeds every job, so ask first. */
async function confirmEmbeddingChange(saved: AiSettings, next: AiSettings): Promise<boolean> {
  const changed = saved.embeddingProvider !== next.embeddingProvider
    || saved.embeddingModel.trim() !== next.embeddingModel
    || Number(saved.embeddingDimensions) !== next.embeddingDimensions;
  if (!changed || !saved.embeddingModel.trim()) return true;
  const total = await getEmbeddingStatus().then((status) => status.documents ?? 0).catch(() => 0);
  const jobs = total ? `${total.toLocaleString()} jobs` : "all jobs";
  const effort = next.embeddingProvider === "Ollama"
    ? "This may take some time."
    : `This may take some time and consume your ${next.embeddingProvider} API quota.`;
  return confirmDecision({
    title: "Change embedding model?",
    message: `Changing the embedding model requires rebuilding the vector index for ${jobs}. ${effort}\n\n`
      + "Existing embeddings will be preserved for future use.",
    confirmLabel: "Change model",
  });
}

export function SettingsPage() {
  return (
    <section className="preferences-workspace" aria-labelledby="settings-title">
      <header className="preferences-heading"><h1 id="settings-title">Settings</h1></header>
      <div className="preferences-layout">
        <section className="appearance-preferences">
          <h2>Appearance</h2>
          <div id="settings-appearance"><AppearanceControl /></div>
        </section>
        <section className="model-preferences" aria-labelledby="model-preferences-title">
          <h2 id="model-preferences-title">AI configuration</h2>
          <div id="preferences-editor"><AiConfiguration /></div>
        </section>
        <section className="model-preferences" aria-labelledby="career-preferences-title">
          <h2 id="career-preferences-title">Career Preferences &amp; Learning</h2>
          <div id="career-preferences-editor"><PreferencesPanel /></div>
        </section>
      </div>
    </section>
  );
}
