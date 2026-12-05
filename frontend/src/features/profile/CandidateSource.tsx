// Where a career tool gets the candidate's background: the saved Profile or a resume PDF.
import { GlassSegmented } from "@zakisheriff/liquid-glass";
import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { FieldNote, ResumeDropzone } from "../../shared/career/CareerFields";
import { useResumePdf, type ExtractedResume } from "../../shared/career/useResumePdf";
import { useAppEvent } from "../../shared/hooks/useEvent";
import { showErrorToast, showToast } from "../../shared/ui/feedback";
import { Icon } from "../../shared/ui/Icon";
import { extractResumePdf, loadProfileContext, type ProfileContext } from "./resumeApi";

const sourceOptions = [
  { label: "Profile", icon: <Icon name="profile" /> },
  { label: "Resume PDF", icon: <Icon name="document" /> },
];

export type CandidateMode = "profile" | "pdf";

export function useCandidateSource<T extends ExtractedResume = ExtractedResume>({ onProfileLoaded, onExtract, onResetPdf }: {
  onProfileLoaded?: (context: ProfileContext) => void;
  onExtract?: (data: T) => void;
  onResetPdf?: () => void;
} = {}) {
  const [mode, setModeState] = useState<CandidateMode>("profile");
  const [resumeText, setResumeText] = useState("");
  const [profileLoading, setProfileLoading] = useState(false);
  const [sourceError, setSourceError] = useState<string | null>(null);
  const modeRef = useRef(mode);
  modeRef.current = mode;
  const profileVersion = useRef(0);
  const callbacks = useRef({ onProfileLoaded, onExtract, onResetPdf });
  callbacks.current = { onProfileLoaded, onExtract, onResetPdf };

  const pdf = useResumePdf<T>({
    extract: (file) => extractResumePdf<T>(file),
    onExtract: (data) => {
      setResumeText(data.text);
      setSourceError(null);
      callbacks.current.onExtract?.(data);
    },
  });

  const loadProfile = useCallback(async () => {
    const version = ++profileVersion.current;
    setProfileLoading(true);
    try {
      const context = await loadProfileContext();
      if (modeRef.current === "pdf" || version !== profileVersion.current) return;
      setResumeText(context.resume_text || "");
      setSourceError(null);
      callbacks.current.onProfileLoaded?.(context);
    } catch (error) {
      if (modeRef.current === "pdf" || version !== profileVersion.current) return;
      setResumeText("");
      showErrorToast(error, { title: "Could not load Profile" });
    } finally {
      if (version === profileVersion.current) setProfileLoading(false);
    }
  }, []);

  const resetPdf = useCallback(() => {
    pdf.reset();
    callbacks.current.onResetPdf?.();
  }, [pdf.reset]);

  const setMode = useCallback((next: CandidateMode) => {
    modeRef.current = next;
    setModeState(next);
    setSourceError(null);
    resetPdf();
    setResumeText("");
    if (next === "profile") void loadProfile();
  }, [loadProfile, resetPdf]);

  useEffect(() => { void loadProfile(); }, [loadProfile]);
  useAppEvent("profile:changed", () => {
    if (modeRef.current === "profile") void loadProfile();
  });

  /** Point at the source that is missing information. */
  function showSourceError(profileMessage: string, pdfMessage = profileMessage) {
    if (modeRef.current === "pdf") {
      pdf.setError(pdfMessage);
      requestAnimationFrame(() => pdf.inputRef.current?.focus({ preventScroll: true }));
    } else {
      setSourceError(profileMessage);
    }
  }

  /** False, with a notice, while the chosen source is still loading. */
  function readyForGeneration(): boolean {
    const isPdf = modeRef.current === "pdf";
    if (isPdf ? !pdf.extracting : !profileLoading) return true;
    showToast(isPdf ? "Your resume PDF is still being read." : "Your Profile is still loading.", { variant: "info" });
    return false;
  }

  function resetToProfile() {
    if (modeRef.current === "pdf") setMode("profile");
    else {
      resetPdf();
      void loadProfile();
    }
  }

  return { mode, setMode, isPdf: mode === "pdf", resumeText, pdf, resetPdf, sourceError, showSourceError, readyForGeneration, resetToProfile };
}

export type CandidateSourceState = ReturnType<typeof useCandidateSource>;

/** The Profile / Resume PDF switch, the PDF picker, and any PDF-only fields. */
export function CandidateSource({ prefix, source, pdfOnly }: { prefix: "int" | "cl"; source: CandidateSourceState; pdfOnly?: ReactNode }) {
  const noteId = useId();
  return (
    <div className="field-group">
      <span className="field-label" id={`${prefix}-source-label`}>Candidate source</span>
      <div data-candidate-source={prefix} data-field-control="" className={source.sourceError ? "has-field-error" : undefined}>
        <GlassSegmented className="candidate-source-segments" aria-label="Candidate source" size="sm" options={sourceOptions}
          value={source.isPdf ? 1 : 0} onChange={(index) => source.setMode(index === 1 ? "pdf" : "profile")} />
      </div>
      <FieldNote id={noteId} message={source.sourceError} />
      <div id={`${prefix}-pdf-source`} className="cl-source-panel" hidden={!source.isPdf}>
        <ResumeDropzone prefix={prefix} inputId={`${prefix}-resume-pdf`} label={source.pdf.label} error={source.pdf.error}
          hasFile={source.pdf.hasFile} inputRef={source.pdf.inputRef} onFile={(file) => void source.pdf.extractFile(file)}
          onRemove={() => { source.resetPdf(); source.pdf.inputRef.current?.focus(); }} />
      </div>
      {source.isPdf && pdfOnly}
    </div>
  );
}
