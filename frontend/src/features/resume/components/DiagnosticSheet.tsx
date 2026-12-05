import type { ReactNode, RefObject } from "react";
import { CareerAction, CareerEditor, ResumeDropzone, SecondaryAction } from "../../../shared/career/CareerFields";
import { Icon } from "../../../shared/ui/Icon";

type ResumePdf = {
  label: string; hasFile: boolean; error: string | null; inputRef: RefObject<HTMLInputElement | null>;
  extractFile: (file: File) => void; reset: () => void;
};

/** Shared layout of the two resume diagnostics: sources, a run action, then the report. */
export function DiagnosticSheet({ mode, sourceOpen, setSourceOpen, pdf, onRemovePdf, resumeText, setResumeText, resumeError,
  extraEditors, loading, onReset, onRun, children }: {
  mode: "score" | "match";
  sourceOpen: boolean;
  setSourceOpen: (open: boolean) => void;
  pdf: ResumePdf;
  onRemovePdf: () => void;
  resumeText: string;
  setResumeText: (value: string) => void;
  resumeError: string | null;
  extraEditors?: ReactNode;
  loading: boolean;
  onReset: () => void;
  onRun: () => void;
  children: ReactNode;
}) {
  const match = mode === "match";
  const prefix = `ats-${mode}`;
  return (
    <section aria-label={match ? "Job match" : "Resume readability"} className="diagnostic-sheet">
      <header className="practice-heading">
        <h1>{match ? "Job match" : "Resume readability"}</h1>
        <div className="workspace-actions">
          <SecondaryAction id={`clear-${prefix}`} label="Reset" icon="refresh" onClick={onReset} />
          <CareerAction action={match ? "run-ats-match" : "run-ats-score"} onClick={onRun} />
        </div>
      </header>
      <details id={`${prefix}-source`} className="diagnostic-source" open={sourceOpen}
        onToggle={(event) => setSourceOpen(event.currentTarget.open)}>
        <summary>
          <Icon name="document" />
          <span>{match ? "Comparison sources" : "Resume source"}</span>
          <Icon name="chevron-right" />
        </summary>
        <div className="diagnostic-inputs">
          <div className="diagnostic-upload">
            <label className="field-label" htmlFor={`${prefix}-file-input`}>Upload PDF</label>
            <ResumeDropzone prefix={prefix} inputId={`${prefix}-file-input`} label={pdf.label} error={pdf.error} hasFile={pdf.hasFile}
              inputRef={pdf.inputRef} onFile={(file) => void pdf.extractFile(file)}
              onRemove={() => { onRemovePdf(); pdf.inputRef.current?.focus(); }} />
            <p className="source-hint">
              {match ? "Use a PDF or paste the resume you want to compare." : "PDFs include layout checks. Pasted text is checked for readability."}
            </p>
          </div>
          <div className="diagnostic-editor">
            <label className="field-label" htmlFor={`${prefix}-resume-text`}>Resume text</label>
            <CareerEditor id={`${prefix}-resume-text`} className="career-textarea" rows={match ? 4 : 7}
              placeholder="Paste your resume, or edit the text extracted from your PDF…"
              value={resumeText} onChange={setResumeText} error={resumeError} />
            {extraEditors}
          </div>
        </div>
      </details>
      <div id={`${prefix}-loading`} className="loading-state" role="status" hidden={!loading}>
        <div className="spinner" />
        <span>{match ? "Comparing requirements with your resume…" : "Analyzing resume readability…"}</span>
      </div>
      {children}
    </section>
  );
}
