import { errorMessage, getJson, HttpError, send } from "../../shared/lib/http";
import type { Profile, ValidationIssue } from "./model";

/** The server rejected specific fields. */
export class ProfileValidationError extends Error {
  constructor(readonly issues: ValidationIssue[]) {
    super("Check highlighted fields.");
  }
}

export function loadProfile(): Promise<Profile> {
  return getJson<Profile>("/api/v1/profile", { failure: "Could not load profile." });
}

/** Save the profile, an import draft, or confirm an import. */
export async function saveProfile(target: { importId: string | null; confirm: boolean }, payload: Profile): Promise<Profile> {
  const { importId, confirm } = target;
  const url = importId
    ? confirm ? `/api/v1/profile/imports/${encodeURIComponent(importId)}/confirm` : `/api/v1/profile/imports/${encodeURIComponent(importId)}`
    : "/api/v1/profile";
  const response = await send(url, { method: confirm ? "POST" : "PUT", json: payload });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 422 && Array.isArray(result.detail)) throw new ProfileValidationError(result.detail);
    throw new HttpError(errorMessage(result.detail, "Could not save profile changes."), response.status);
  }
  return result as Profile;
}

export type ProfileImport = { import_id: string; draft: Profile; warnings?: string[] };

/** Read a resume PDF or LaTeX file into an import draft. */
export async function importResume(file: File): Promise<ProfileImport> {
  const form = new FormData();
  form.append("file", file, file.name);
  const response = await send("/api/v1/profile/resumes", { method: "POST", body: form, timeoutMs: 180000 });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new HttpError(errorMessage(result.detail, "Resume import failed."), response.status);
  return result as ProfileImport;
}
