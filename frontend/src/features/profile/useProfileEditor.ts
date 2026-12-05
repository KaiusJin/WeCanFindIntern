// The Profile editor: the draft being edited, autosave, field errors and the
// resume import draft that can be applied or discarded.
import { useEffect, useState } from "react";
import { emit } from "../../shared/events";
import { errorMessage, HttpError } from "../../shared/lib/http";
import { confirmDecision, showToast } from "../../shared/ui/feedback";
import { importResume, loadProfile, ProfileValidationError, saveProfile } from "./api";
import {
  chapterOf, completionPercent, draftEntry, emptyProfile, formatErrors, issuePaths, mergeImport, SECTIONS, toDraft, toPayload,
  type Draft, type FieldPath, type Profile, type SectionKey,
} from "./model";

export type Chapter = "basics" | SectionKey;
export type SaveState = "" | "pending" | "saved" | "error";
export type ImportMode = "resume" | "latex";

type Setters = {
  setDraft: (draft: Draft) => void;
  setErrors: (errors: Record<FieldPath, string>) => void;
  setChapter: (chapter: Chapter) => void;
  setStatus: (status: { text: string; state: SaveState }) => void;
  setImportDraft: (draft: { id: string; summary: string } | null) => void;
  setCompletion: (percent: number | null) => void;
  setApplying: (applying: boolean) => void;
  setFocus: (selector: string | null) => void;
};

const AUTOSAVE_DELAY = 650;
const NOT_SAVED = "Check highlighted fields · Changes not saved";

/** The selector of the control for a field path. */
export function fieldSelector(path: FieldPath): string {
  const [head, field] = path.split(".");
  return head === "basics"
    ? `[data-profile-basic="${CSS.escape(field)}"]`
    : `[data-entry-key="${CSS.escape(head)}"] [data-profile-field="${CSS.escape(field)}"]`;
}

function createController(set: Setters) {
  let draft: Draft = toDraft(emptyProfile());
  let errors: Record<FieldPath, string> = {};
  let base: Profile | null = null;
  let saved: Profile | null = null;
  let importId: string | null = null;
  let dirty = false;
  let inFlight = false;
  let queued = false;
  let forceQueued = false;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const status = (text: string, state: SaveState = "") => set.setStatus({ text, state });
  const setDraft = (next: Draft) => { draft = next; set.setDraft(next); };
  const setErrors = (next: Record<FieldPath, string>) => { errors = next; set.setErrors(next); };

  function reveal(path: FieldPath) {
    set.setChapter(chapterOf(draft, path));
    set.setFocus(fieldSelector(path));
  }

  function replace(profile: Profile, completion: number | null = null) {
    base = profile;
    setDraft(toDraft(profile));
    // Existing malformed addresses are marked without moving focus.
    setErrors(formatErrors(draft));
    set.setCompletion(completion);
  }

  function schedule(immediate = false) {
    dirty = true;
    status(importId ? "Unsaved draft changes" : "Unsaved changes");
    clearTimeout(timer);
    if (inFlight) {
      queued = true;
      return;
    }
    timer = setTimeout(() => void save(), immediate ? 0 : AUTOSAVE_DELAY);
  }

  function edited(path: FieldPath, next: Draft) {
    setDraft(next);
    if (errors[path]) {
      const rest = { ...errors };
      delete rest[path];
      setErrors(rest);
    }
    set.setCompletion(null);
    schedule();
  }

  async function save({ force = false } = {}): Promise<void> {
    if (inFlight) {
      queued = true;
      if (force) {
        dirty = true;
        forceQueued = true;
      }
      return;
    }
    if (!force && !dirty) return;
    clearTimeout(timer);
    timer = undefined;

    const invalid = formatErrors(draft);
    if (Object.keys(invalid).length) {
      setErrors({ ...errors, ...invalid });
      if (force) reveal(Object.keys(invalid)[0]);
      dirty = true;
      status(NOT_SAVED, "error");
      return;
    }
    inFlight = true;
    queued = false;
    dirty = false;
    status(importId ? "Saving draft…" : "Saving…", "pending");

    const { payload, entryKeys } = toPayload(draft, base);
    const sentImport = importId;
    const confirming = Boolean(sentImport && force);
    if (confirming) set.setApplying(true);
    try {
      let result: Profile;
      try {
        result = await saveProfile({ importId: sentImport, confirm: confirming }, payload);
      } catch (error) {
        if (!(error instanceof ProfileValidationError)) throw error;
        if (queued) return;
        const found = issuePaths(error.issues, entryKeys);
        if (!found.length) throw new Error("Could not save profile changes.");
        setErrors({ ...errors, ...Object.fromEntries(found) });
        if (force) reveal(found[0][0]);
        dirty = true;
        status(NOT_SAVED, "error");
        return;
      }
      if (importId !== sentImport) {
        if (!sentImport) saved = result;
        return;
      }
      if (confirming) {
        importId = null;
        set.setImportDraft(null);
      }
      // New entries get their ids from the response; keep edits made meanwhile.
      const sections = { ...draft.sections };
      for (const section of SECTIONS) {
        const sources = new Map(entryKeys[section.key].map((key, index) => [key, result[section.key]?.[index]]));
        sections[section.key] = draft.sections[section.key].map((entry) => {
          const source = sources.get(entry.key);
          return source ? { ...entry, source } : entry;
        });
      }
      setDraft({ ...draft, sections });
      base = result;
      if (!sentImport || confirming) {
        saved = result;
        emit("profile:changed");
      }
      set.setCompletion(result.completion_percent ?? null);
      if (confirming) {
        const pending = dirty || queued;
        status(pending ? "Import applied · Unsaved changes" : "Import applied · All changes saved", pending ? "" : "saved");
        set.setFocus("#profile-autofill-resume");
      } else if (!dirty && !queued) {
        status(sentImport ? "Draft saved · Apply import to update your profile" : "All changes saved", "saved");
      }
    } catch (error) {
      dirty = true;
      status("Changes not saved", "error");
      showToast(errorMessage(error, "Could not save profile changes."), { variant: "error" });
    } finally {
      inFlight = false;
      if (confirming) set.setApplying(false);
      const again = forceQueued;
      forceQueued = false;
      if (queued) {
        queued = false;
        if (again) void save({ force: true });
        else schedule(true);
      }
    }
  }

  return {
    async load() {
      try {
        const loaded = await loadProfile();
        if (dirty || inFlight) return;
        saved = loaded;
        if (!importId) {
          replace(loaded, loaded.completion_percent ?? null);
          status("All changes saved", "saved");
        }
      } catch (error) {
        showToast(errorMessage(error, "Profile unavailable."), { variant: "error" });
      }
    },

    editBasic(key: string, value: string) {
      edited(`basics.${key}`, { ...draft, basics: { ...draft.basics, [key]: value } });
    },

    editEntry(section: SectionKey, entryKey: string, field: string, value: string) {
      const entries = draft.sections[section].map((entry) =>
        entry.key === entryKey ? { ...entry, values: { ...entry.values, [field]: value } } : entry);
      edited(`${entryKey}.${field}`, { ...draft, sections: { ...draft.sections, [section]: entries } });
    },

    /** A field lost focus or a choice was made: save now if anything changed. */
    commit() {
      if (dirty) schedule(true);
    },

    add(section: SectionKey) {
      if (section === "skills") {
        const empty = draft.sections.skills.find((entry) => !entry.values.name?.trim());
        if (empty) {
          set.setFocus(fieldSelector(`${empty.key}.name`));
          return;
        }
      }
      const config = SECTIONS.find((item) => item.key === section)!;
      const entry = draftEntry(config);
      setDraft({ ...draft, sections: { ...draft.sections, [section]: [...draft.sections[section], entry] } });
      set.setCompletion(null);
      set.setFocus(fieldSelector(`${entry.key}.${config.fields[0][0]}`));
    },

    async remove(section: SectionKey, entryKey: string) {
      const entry = draft.sections[section].find((item) => item.key === entryKey);
      if (!entry) return;
      const filled = Object.values(entry.values).map((value) => value.trim()).find(Boolean);
      if (filled) {
        const config = SECTIONS.find((item) => item.key === section)!;
        const confirmed = await confirmDecision({
          title: `Remove this ${config.singular}?`,
          message: `“${filled}” will be removed from ${importId ? "this import draft" : "your profile"}.`,
          confirmLabel: "Remove",
          destructive: true,
        });
        if (!confirmed || !draft.sections[section].some((item) => item.key === entryKey)) return;
      }
      setDraft({ ...draft, sections: { ...draft.sections, [section]: draft.sections[section].filter((item) => item.key !== entryKey) } });
      setErrors(Object.fromEntries(Object.entries(errors).filter(([path]) => !path.startsWith(`${entryKey}.`))));
      set.setCompletion(null);
      set.setFocus(`[data-profile-add="${section}"]`);
      schedule(true);
    },

    /** Turn a resume into an import draft. Returns a field message for problems with the file itself. */
    async preview(file: File): Promise<string | null> {
      let result;
      try {
        result = await importResume(file);
      } catch (error) {
        const message = errorMessage(error, "Resume import failed.");
        if (error instanceof HttpError && [400, 413, 415, 422].includes(error.status)) return message;
        showToast(message, { variant: "error" });
        return "";
      }
      clearTimeout(timer);
      importId = result.import_id;
      dirty = false;
      replace(mergeImport(saved, result.draft));
      const basicsImported = Object.values(result.draft.basics || {}).some(Boolean);
      const imported = SECTIONS.filter((section) => result.draft[section.key]?.length);
      set.setChapter(basicsImported ? "basics" : imported[0]?.key || "basics");
      const names = imported.map((section) => section.title.toLowerCase());
      if (basicsImported) names.unshift("basic information");
      const review = names.length ? `Review changes to ${names.join(", ")}.` : "Review the fields before applying this import.";
      set.setImportDraft({ id: result.import_id, summary: [review, ...(result.warnings || [])].join(" ") });
      status("Import ready to review");
      return null;
    },

    apply() {
      dirty = true;
      void save({ force: true });
    },

    async discard() {
      const id = importId;
      const confirmed = await confirmDecision({
        title: "Discard this import?",
        message: "Your saved profile will be restored and edits to this draft will be discarded.",
        confirmLabel: "Discard draft",
        destructive: true,
      });
      if (!confirmed || !id || importId !== id) return;
      clearTimeout(timer);
      dirty = false;
      importId = null;
      set.setImportDraft(null);
      status("Import discarded · Saved profile restored", "saved");
      replace(saved || emptyProfile(), saved?.completion_percent ?? null);
      set.setFocus("#profile-autofill-resume");
    },

    get importing() {
      return importId !== null;
    },
  };
}

export type ProfileController = ReturnType<typeof createController>;

export function useProfileEditor() {
  const [draft, setDraft] = useState<Draft>(() => toDraft(emptyProfile()));
  const [errors, setErrors] = useState<Record<FieldPath, string>>({});
  const [chapter, setChapter] = useState<Chapter>("basics");
  const [status, setStatus] = useState<{ text: string; state: SaveState }>({ text: "", state: "" });
  const [importDraft, setImportDraft] = useState<{ id: string; summary: string } | null>(null);
  const [completion, setCompletion] = useState<number | null>(null);
  const [applying, setApplying] = useState(false);
  const [focus, setFocus] = useState<string | null>(null);
  const [controller] = useState(() => createController({
    setDraft, setErrors, setChapter, setStatus, setImportDraft, setCompletion, setApplying, setFocus,
  }));

  // Focus moves after the render that shows the target.
  useEffect(() => {
    if (!focus) return;
    const target = document.querySelector<HTMLElement>(focus);
    target?.focus({ preventScroll: true });
    target?.scrollIntoView({ block: "nearest" });
    setFocus(null);
  }, [focus]);

  return {
    controller, draft, errors, chapter, setChapter, status, importDraft, applying,
    completion: completion ?? completionPercent(draft),
  };
}
