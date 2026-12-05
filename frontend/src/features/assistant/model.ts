import type { JobContext } from "../../shared/events";

export type Session = { id: string; title: string };
export type Message = { id: string; role: "user" | "assistant"; content: string };
export type AgentJob = {
  job_id: string; source?: "public" | "waterloo_work"; title?: string;
  company?: string; company_name?: string; location?: string; location_text?: string;
  application_deadline?: string; match_score?: number; fit_score?: number; matched_skills?: string[];
};
export type ToolCall = {
  id: string; message_id?: string | null; tool_name: string; status: string;
  result?: { data?: { recommendations?: AgentJob[]; public?: AgentJob[]; waterloo_work?: AgentJob[] } } | null;
};
export type Approval = { id: string; tool_name: string; preview: Record<string, unknown> };
export type Turn = { session: Session; message: Message; tool_calls: ToolCall[]; pending_approval?: Approval | null; approval?: Approval };
export type StreamEvent =
  | { type: "text_delta"; delta: string }
  | { type: "tool"; tool_call: ToolCall }
  | { type: "approval"; approval: Approval }
  | { type: "error"; detail?: string }
  | { type: "done"; result: Turn };
export type ChatMessage = Message & { calls: ToolCall[]; thinking?: boolean; stopped?: boolean };
export type Memory = { id: string; memory_type: string; content: string };
export const SESSION_STORAGE_KEY = "wecanfindintern_agent_session_v1";
export const MAX_ATTACHED_JOBS = 5;
export const jobKey = (job: AgentJob) => `${job.source || "public"}:${job.job_id}`;
export const contextKey = (job: JobContext) => `${job.source}:${job.id}`;

export function attachJob(attached: JobContext[], job: JobContext): JobContext[] {
  if (attached.some((item) => contextKey(item) === contextKey(job))) return attached;
  if (attached.length >= MAX_ATTACHED_JOBS) throw new Error(`You can attach up to ${MAX_ATTACHED_JOBS} jobs at once.`);
  return [...attached, job];
}

export function buildContext(attached: JobContext[]) {
  return attached.length ? { jobs: attached.map((job) => ({
    id: job.id, source: job.source, title: job.title, company: job.company, location: job.location,
    work_mode: job.workMode, application_deadline: job.applicationDeadline, jd: job.jd.slice(0, 30000),
  })) } : null;
}

export function recommendations(calls: ToolCall[]): AgentJob[] {
  const jobs = new Map<string, AgentJob>();
  for (const call of calls) {
    if (call.status !== "succeeded") continue;
    const data = call.result?.data;
    const entries = call.tool_name === "recommend_jobs" ? data?.recommendations || []
      : call.tool_name === "search_jobs" ? [...(data?.waterloo_work || []), ...(data?.public || [])] : [];
    for (const job of entries) if (job?.job_id) jobs.set(jobKey(job), { ...jobs.get(jobKey(job)), ...job });
  }
  return [...jobs.values()];
}

const TRACKER_WRITES = new Set(["add_into_tracker", "update_tracker_stage", "remove_from_tracker", "remove_interested"]);
export function turnEffects(turn: Turn) {
  const calls = turn.tool_calls.filter((call) => call.status === "succeeded");
  return { applications: calls.some((call) => TRACKER_WRITES.has(call.tool_name)), profile: calls.some((call) => call.tool_name === "update_profile") };
}

export function restoreSession(raw: string | null): { sessionId: string | null; sessions: Session[] } {
  try {
    const saved = JSON.parse(raw || "null");
    return {
      sessionId: typeof saved?.sessionId === "string" ? saved.sessionId : null,
      sessions: Array.isArray(saved?.sessions) ? saved.sessions.filter((s: Session) => s && typeof s.id === "string" && typeof s.title === "string") : [],
    };
  } catch { return { sessionId: null, sessions: [] }; }
}

export function memoryTypeLabel(type: string) {
  const labels: Record<string, string> = { USER_PREFERENCE: "Job preference", SKILL_PROFILE: "Skills", EDUCATION_PROFILE: "Education", CAREER_CONTEXT: "Career context", WORKFLOW_PREFERENCE: "Workflow" };
  return labels[type] || (type || "Remembered detail").replaceAll("_", " ");
}

export function approvalPreview(preview: Record<string, unknown>): { title: string; rows: string[] } {
  const records = (key: string) => Array.isArray(preview[key]) ? preview[key] as Record<string, unknown>[] : [];
  if (preview.action === "add_into_tracker") return { title: "Add to Interested", rows: records("jobs").map((j) => `${j.source} · ${j.title || j.job_id} · ${j.company || ""}${j.already_tracked ? " · already tracked" : ""}`) };
  if (preview.action === "update_tracker_stage") return { title: `Change stage → ${preview.stage}`, rows: records("records").map((r) => `${r.title} @ ${r.company} — ${r.current_stage} → ${r.new_stage}`) };
  if (["remove_from_tracker", "remove_interested"].includes(String(preview.action))) return { title: "Remove from Tracker", rows: records(Array.isArray(preview.records) ? "records" : "jobs").map((r) => `${r.source || "tracker"} · ${r.title || r.job_id || r.application_id} · ${r.status === "not_found" ? "not found" : r.stage || ""}`) };
  if (preview.action === "update_profile") return { title: `Profile changes (${preview.change_count})`, rows: records("changes").map((c) => `${c.section}.${c.field}: ${c.old ?? "—"} → ${c.new ?? "—"}`) };
  return { title: "Action details", rows: [JSON.stringify(preview, null, 2)] };
}
