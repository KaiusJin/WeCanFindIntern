import { sendJson } from "../../shared/lib/http";
import type { AiConfig } from "../settings";
import type { Commentary, MatchResult, ReadinessResult } from "./model";

function post<T>(url: string, payload: unknown, failure: string): Promise<T> {
  return sendJson<T>(url, "POST", payload, { timeoutMs: 30000, failure });
}

export function scoreResume(resumeText: string): Promise<ReadinessResult> {
  return post("/api/v1/ats/score", { resume_text: resumeText }, "Resume ATS scoring failed.");
}

export function matchResume(resumeText: string, jobDescription: string): Promise<MatchResult> {
  return post("/api/v1/ats/match", { resume_text: resumeText, job_description: jobDescription }, "Job match calculation failed.");
}

export type CommentaryResponse = { ok?: boolean; commentary?: Commentary; error?: string };

export function requestCommentary(kind: "score" | "match", payload: Record<string, unknown>, config: AiConfig): Promise<CommentaryResponse> {
  return post(`/api/v1/ats/${kind}/commentary`, {
    ...payload,
    provider: config.provider,
    model_name: config.model_name,
    api_key: config.api_key,
    api_base: config.api_base || "",
  }, "AI feedback could not be generated.");
}
