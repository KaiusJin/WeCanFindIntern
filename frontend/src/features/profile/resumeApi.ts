// Resume extraction and the Profile-derived candidate context, shared with the career tools.
import { getJson, send } from "../../shared/lib/http";
import { ResumeFileError, type ExtractedResume } from "../../shared/career/useResumePdf";

export type ProfileContext = { resume_text?: string; [key: string]: unknown };

export async function extractResumePdf<T extends ExtractedResume = ExtractedResume>(file: File): Promise<T> {
  if (!/\.pdf$/i.test(file.name)) throw new ResumeFileError("Choose a PDF file.");
  if (file.size > 8 * 1024 * 1024) throw new ResumeFileError("Choose a PDF of 8 MB or less.");
  const form = new FormData();
  form.append("file", file);
  const response = await send("/api/v1/resumes/extract-pdf", { method: "POST", body: form, timeoutMs: 0 });
  const result = await response.json().catch(() => ({}));
  if ([400, 413, 415, 422].includes(response.status)) {
    throw new ResumeFileError(typeof result.detail === "string" ? result.detail : "Choose a readable, text-based PDF.");
  }
  if (!response.ok || !result.ok || !result.text) {
    throw new Error(result.detail || result.error || "Resume extraction failed.");
  }
  return result as T;
}

export function loadProfileContext(): Promise<ProfileContext> {
  return getJson<ProfileContext>("/api/v1/profile/context", { failure: "Could not load Profile." });
}
