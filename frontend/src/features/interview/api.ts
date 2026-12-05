import { getJson, request } from "../../shared/lib/http";
import { readSseEvents } from "../../shared/lib/sse";
import type { AiConfig } from "../settings";
import type { Analysis, Question, SessionDetail, SessionSummary, Trend } from "./model";

type QuestionEvent =
  | { type: "question"; question: Question }
  | { type: "error"; detail?: string }
  | { type: "done"; questions?: Question[]; session_id?: string };

/** Stream generated questions; each event is handed to `onEvent` as it arrives. */
export async function generateQuestions(jobDescription: string, resumeText: string, config: AiConfig, onEvent: (event: QuestionEvent) => void) {
  const response = await request("/api/v1/interview/sessions/stream", {
    method: "POST",
    json: {
      job_description: jobDescription,
      resume_text: resumeText,
      provider: config.provider,
      model_name: config.model_name,
      api_key: config.api_key,
      api_base: config.api_base || "",
    },
    timeoutMs: 180000,
    failure: "Interview questions could not be generated.",
  });
  for await (const event of readSseEvents<QuestionEvent>(response)) onEvent(event);
}

export async function analyzeAnswer(form: FormData): Promise<Analysis> {
  const response = await request("/api/v1/interview/analyze", {
    method: "POST", body: form, timeoutMs: 180000, failure: "The interview answer could not be analyzed.",
  });
  const data = await response.json() as Analysis;
  if (!data.ok) throw new Error(data.error || "Analysis failed");
  return data;
}

export async function loadHistory(): Promise<{ trend: Trend; sessions: SessionSummary[] }> {
  const failure = "Could not load practice history. Try refreshing the list.";
  const [trend, sessions] = await Promise.all([
    getJson<Trend>("/api/v1/interview/trend", { failure }),
    getJson<SessionSummary[]>("/api/v1/interview/sessions", { failure }),
  ]);
  return { trend, sessions };
}

export function loadSession(id: string): Promise<SessionDetail> {
  return getJson(`/api/v1/interview/sessions/${encodeURIComponent(id)}`, { failure: "Could not load session" });
}

export async function deleteSession(id: string): Promise<void> {
  await request(`/api/v1/interview/sessions/${encodeURIComponent(id)}`, { method: "DELETE", failure: "Could not delete session" });
}
