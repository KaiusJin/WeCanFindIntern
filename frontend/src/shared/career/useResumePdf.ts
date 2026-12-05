import { useCallback, useRef, useState } from "react";
import { showErrorToast } from "../ui/feedback";

export const DEFAULT_FILE_LABEL = "Click or drag & drop resume PDF";

/** A problem with the chosen file itself, shown next to the file picker. */
export class ResumeFileError extends Error {}

export type ExtractedResume = { ok?: boolean; text: string; [key: string]: unknown };

/**
 * State for a resume PDF picker. A newer file or a reset makes the result of an
 * earlier extraction irrelevant, so only the latest extraction updates the form.
 */
export function useResumePdf<T extends ExtractedResume>({ extract, onExtract, extractingLabel = (file) => `Extracting from ${file.name}…` }: {
  extract: (file: File) => Promise<T>;
  onExtract: (data: T) => void | Promise<void>;
  extractingLabel?: (file: File) => string;
}) {
  const [label, setLabel] = useState(DEFAULT_FILE_LABEL);
  const [hasFile, setHasFile] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [extracting, setExtracting] = useState(false);
  const version = useRef(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const latest = useRef({ extract, onExtract, extractingLabel });
  latest.current = { extract, onExtract, extractingLabel };

  const reset = useCallback(() => {
    version.current += 1;
    setExtracting(false);
    setError(null);
    setHasFile(false);
    setLabel(DEFAULT_FILE_LABEL);
    if (inputRef.current) inputRef.current.value = "";
  }, []);

  const extractFile = useCallback(async (file: File) => {
    const current = ++version.current;
    setExtracting(true);
    setError(null);
    setHasFile(true);
    setLabel(latest.current.extractingLabel(file));
    try {
      const data = await latest.current.extract(file);
      if (current !== version.current) return;
      setLabel(`✓ Extracted from ${file.name}`);
      await latest.current.onExtract(data);
    } catch (problem) {
      if (current !== version.current) return;
      if (inputRef.current) inputRef.current.value = "";
      setLabel(DEFAULT_FILE_LABEL);
      setHasFile(false);
      if (problem instanceof ResumeFileError) {
        setError(problem.message);
        requestAnimationFrame(() => {
          if (!inputRef.current?.closest(".tab-pane[hidden]")) inputRef.current?.focus({ preventScroll: true });
        });
      } else showErrorToast(problem, { title: "Resume upload failed" });
    } finally {
      if (current === version.current) setExtracting(false);
    }
  }, []);

  return { label, hasFile, error, setError, extracting, extractFile, reset, inputRef };
}
