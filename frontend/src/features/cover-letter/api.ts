import { request } from "../../shared/lib/http";
import { readSseEvents } from "../../shared/lib/sse";

export type Contact = { full_name: string; email: string; phone: string; linkedin: string; address?: string };

export type LetterResult = {
  ok: boolean;
  text: string;
  error?: string;
  review_approved?: boolean | null;
  review_attempts?: number;
  review_summary?: string;
  review_unsupported_claims?: string[];
  review_issues?: string[];
};

export type LetterRequest = Record<string, unknown>;
type StreamEvent = { type: "stage"; stage: string; attempt?: number } | { type: "done"; result: LetterResult };

/** Generate a letter, reporting writer/reviewer stages as they stream in. */
export async function generateLetter(payload: LetterRequest, onStage: (stage: string, attempt?: number) => void): Promise<LetterResult> {
  const response = await request("/api/v1/cover-letter/generate/stream", {
    method: "POST", json: payload, timeoutMs: 300000, failure: "Cover letter generation failed.",
  });
  let result: LetterResult | null = null;
  for await (const event of readSseEvents<StreamEvent>(response)) {
    if (event.type === "stage") onStage(event.stage, event.attempt);
    else if (event.type === "done") result = event.result;
  }
  if (!result) throw new Error("Generation ended without a result");
  if (!result.ok) throw new Error(result.error || "Generation failed");
  return result;
}

export async function exportLetter(body: string, userInfo: Contact, format: "docx" | "pdf"): Promise<Blob> {
  const response = await request("/api/v1/cover-letter/export", {
    method: "POST", json: { body, user_info: userInfo, format }, failure: "The cover letter could not be exported.",
  });
  return response.blob();
}

