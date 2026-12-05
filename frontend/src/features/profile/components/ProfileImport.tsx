// Import a resume PDF or LaTeX source into an editable draft, then apply or discard it.
import { GlassButton, GlassSheet } from "@zakisheriff/liquid-glass";
import { useCallback, useId, useRef, useState, type KeyboardEvent } from "react";
import { FieldNote } from "../../../shared/career/CareerFields";
import { Icon } from "../../../shared/ui/Icon";
import type { ImportMode, ProfileController } from "../useProfileEditor";

type Props = {
  controller: ProfileController;
  importDraft: { id: string; summary: string } | null;
  applying: boolean;
};

export function ProfileImport({ controller, importDraft, applying }: Props) {
  const [dialog, setDialog] = useState<HTMLDialogElement | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const focusAfterClose = useRef<HTMLElement | null>(null);
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<ImportMode>("resume");
  const [file, setFile] = useState<File | null>(null);
  const [source, setSource] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const noteId = useId();
  const isResume = mode === "resume";
  const title = isResume ? "Autofill from resume" : "Autofill from LaTeX";

  function show(next: ImportMode, trigger: HTMLElement) {
    if (busy || !dialog) return;
    focusAfterClose.current = trigger;
    setMode(next);
    setError(null);
    dialog.showModal();
    setOpen(true);
  }

  const finishClose = useCallback(() => {
    if (dialog?.open) dialog.close();
    focusAfterClose.current?.focus();
  }, [dialog]);

  function dismiss() {
    // The library listens for Escape on window. A native error dialog opened
    // above this sheet must get the first opportunity to handle that key.
    const focusedDialog = document.activeElement?.closest("dialog");
    if (!dialog?.open || (focusedDialog && focusedDialog !== dialog)) return;
    setOpen(false);
    if (!dialog.querySelector(".lg-sheet")) finishClose();
  }

  const sheetContent = useCallback((content: HTMLDivElement | null) => {
    if (!content) return;
    // The native modal supplies top-layer semantics and inertness. Its
    // animated sheet is the document inside that modal.
    const surface = content.closest<HTMLElement>(".lg-sheet")!;
    surface.setAttribute("role", "document");
    surface.removeAttribute("aria-modal");
    return finishClose;
  }, [finishClose]);

  function wrapTab(event: KeyboardEvent<HTMLDialogElement>) {
    if (event.key !== "Tab") return;
    const controls = event.currentTarget.querySelectorAll<HTMLElement>("button:enabled, textarea:enabled");
    if (!controls.length) return;
    const first = controls[0], last = controls[controls.length - 1];
    if (event.shiftKey && (event.target === first || event.target === event.currentTarget.querySelector(".lg-sheet"))) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && event.target === last) {
      event.preventDefault();
      first.focus();
    }
  }

  async function preview() {
    if (busy) return;
    const chosen = isResume ? file : source.trim() ? new File([source], "pasted-resume.tex", { type: "application/x-tex" }) : null;
    if (!chosen) {
      setError(isResume ? "Choose a PDF resume to preview it." : "Paste your LaTeX source to preview it.");
      return;
    }
    setError(null);
    setBusy(true);
    try {
      const problem = await controller.preview(chosen);
      if (problem === null) {
        focusAfterClose.current = document.getElementById("profile-apply-draft");
        setOpen(false);
      } else if (problem) {
        setError(problem);
      }
    } finally {
      setBusy(false);
    }
  }

  const invalid = error ? { "aria-invalid": true as const, "aria-describedby": noteId } : {};
  return (
    <>
      <GlassButton id="profile-autofill-resume" size="sm" icon={<Icon name="upload" />} aria-disabled={busy}
        onClick={(event) => show("resume", event.currentTarget)}>
        Import resume
      </GlassButton>
      <GlassButton id="profile-autofill-latex" size="sm" aria-disabled={busy} onClick={(event) => show("latex", event.currentTarget)}>
        Import LaTeX
      </GlassButton>
      <div id="profile-draft-review" className="profile-draft-review" role="group" aria-label="Import draft" hidden={!importDraft}>
        <details>
          <summary>Import draft</summary>
          <p id="profile-draft-summary">{importDraft?.summary}</p>
        </details>
        <GlassButton id="profile-apply-draft" size="sm" variant="tinted" tint="var(--accent)" disabled={applying} onClick={controller.apply}>
          {applying ? "Applying…" : "Apply import"}
        </GlassButton>
        <GlassButton id="profile-discard-draft" size="sm" disabled={applying} onClick={() => void controller.discard()}>Discard</GlassButton>
      </div>
      <dialog id="profile-autofill-dialog" className="app-modal-sheet profile-import-sheet" ref={setDialog} aria-label={title}
        onCancel={(event) => { event.preventDefault(); dismiss(); }} onKeyDown={wrapTab}>
        <input id="profile-resume-file" ref={fileInput} type="file" accept=".pdf,application/pdf" hidden
          onChange={(event) => { setFile(event.currentTarget.files?.[0] ?? null); setError(null); }} />
        {dialog && <GlassSheet open={open} onClose={dismiss} container={dialog} aria-label={title}>
          <div ref={sheetContent} className="profile-import-content">
            <header className="profile-autofill-dialog-head">
              <h2 id="profile-autofill-title">{title}</h2>
              <GlassButton id="profile-autofill-close" size="sm" icon={<Icon name="close" />} aria-label="Close import" onClick={dismiss} />
            </header>
            <p className="profile-help" id="profile-autofill-guidance">
              {isResume ? "Choose a text-based PDF to create an editable draft." : "Paste your LaTeX source to create an editable draft."}
              {" "}Review the fields before applying your import.
            </p>
            {isResume ? (
              <div className={error ? "profile-autofill-panel has-field-error" : "profile-autofill-panel"} data-field-control="">
                <GlassButton id="profile-resume-file-picker" icon={<Icon name="upload" />} {...invalid} onClick={() => fileInput.current?.click()}>
                  Choose PDF resume
                </GlassButton>
                <span id="profile-resume-file-name" className="profile-autofill-file-name" role="status">{file?.name || "No file selected"}</span>
              </div>
            ) : (
              <textarea id="profile-latex-source" aria-label="LaTeX source" className={error ? "career-textarea profile-code-input has-field-error" : "career-textarea profile-code-input"}
                rows={8} spellCheck={false} value={source} {...invalid}
                onChange={(event) => { setSource(event.currentTarget.value); setError(null); }}
                placeholder={"\\documentclass{article}\n\\begin{document}\n...\n\\end{document}"} />
            )}
            <FieldNote id={noteId} message={error} />
            <div className="profile-autofill-dialog-actions">
              <GlassButton id="profile-autofill-submit" variant="tinted-filled" disabled={busy} onClick={() => void preview()}>
                {busy ? "Reading document…" : "Preview import"}
              </GlassButton>
            </div>
          </div>
        </GlassSheet>}
      </dialog>
    </>
  );
}
