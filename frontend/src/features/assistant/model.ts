import type { JobContext } from "../../shared/events";

export type Session = { id: string; title: string };

export type AgentCard = {
  kind: string;
  title?: string;
  data: Record<string, unknown>;
};

export type Message = {
  id: string;
  role: "user" | "assistant";
  content: string;
  turn_id?: string | null;
  cards?: AgentCard[];
};

export type AgentJob = {
  job_id: string;
  source?: "public" | "waterloo_work";
  title?: string;
  company?: string;
  company_name?: string;
  location?: string;
  location_text?: string;
  work_mode?: string;
  application_deadline?: string;
  match_score?: number;
  fit_score?: number;
  matched_skills?: string[];
  reasons?: string[];
  band?: string;
  exploration?: boolean;
};

export type WaitingInterrupt = {
  interrupt_id: string;
  kind: "approval" | "questions" | "choice" | "scope" | "feedback" | string;
  payload: Record<string, unknown>;
};

export type AgentWorkflow = {
  id: string;
  session_id: string;
  name: string;
  title: string;
  status: "running" | "waiting" | "completed" | "failed" | "cancelled";
  waiting?: WaitingInterrupt | null;
  result?: Record<string, unknown> | null;
  error?: string | null;
};

export type AgentTurn = {
  id: string;
  session_id: string;
  kind: "message" | "resume" | "start";
  status: "running" | "completed" | "failed" | "cancelled";
  error?: string | null;
};

export type TurnStarted = {
  turn_id: string;
  session_id: string;
  workflow_id?: string | null;
};

export type TurnStepStatus = {
  label: string;
  current?: number | null;
  total?: number | null;
};

export type TurnEvent =
  | { seq: number; type: "turn.started"; turn_id: string }
  | { seq: number; type: "text_delta"; delta: string }
  | { seq: number; type: "step"; node: string; label: string; status: "started" | "finished"; workflow_id?: string }
  | { seq: number; type: "progress"; message: string; current?: number | null; total?: number | null; workflow_id?: string }
  | { seq: number; type: "card"; card: AgentCard; workflow_id?: string }
  | { seq: number; type: "workflow"; workflow_id: string; name: string; title?: string; status: string; error?: string }
  | {
      seq: number;
      type: "interrupt";
      workflow_id: string;
      workflow: string;
      title?: string;
      interrupt_id: string;
      kind: string;
      payload: Record<string, unknown>;
    }
  | { seq: number; type: "error"; status?: number; detail?: string }
  | { seq: number; type: "done" }
  | { seq: number; type: "turn.finished"; status: string };

export type ChatMessage = Message & {
  cards: AgentCard[];
  thinking?: boolean;
  stopped?: boolean;
};

export const SESSION_STORAGE_KEY = "wecanfindintern_agent_session_v2";
export const MAX_ATTACHED_JOBS = 5;
export const jobKey = (job: AgentJob) => `${job.source || "public"}:${job.job_id}`;
export const contextKey = (job: JobContext) => `${job.source}:${job.id}`;

export function attachJob(attached: JobContext[], job: JobContext): JobContext[] {
  if (attached.some((item) => contextKey(item) === contextKey(job))) return attached;
  if (attached.length >= MAX_ATTACHED_JOBS) {
    throw new Error(`You can attach up to ${MAX_ATTACHED_JOBS} jobs at once.`);
  }
  return [...attached, job];
}

export function buildContext(attached: JobContext[]) {
  return attached.length
    ? {
        jobs: attached.map((job) => ({
          id: job.id,
          source: job.source,
          title: job.title,
          company: job.company,
          location: job.location,
          work_mode: job.workMode,
          application_deadline: job.applicationDeadline,
          jd: job.jd.slice(0, 30000),
        })),
      }
    : null;
}

function cardJobs(card: AgentCard): AgentJob[] {
  const data = card.data || {};
  if (card.kind === "jobs") return Array.isArray(data.items) ? (data.items as AgentJob[]) : [];
  if (card.kind === "job_detail" || card.kind === "job_analysis") {
    return data.job && typeof data.job === "object" ? [data.job as AgentJob] : [];
  }
  if (card.kind === "comparison") return Array.isArray(data.jobs) ? (data.jobs as AgentJob[]) : [];
  return [];
}

/** Jobs shown as cards: search results plus the jobs a detail, analysis or comparison is about. */
export function jobsFromCards(cards: AgentCard[]): AgentJob[] {
  const jobs = new Map<string, AgentJob>();
  for (const card of cards) {
    for (const job of cardJobs(card)) {
      if (job?.job_id) jobs.set(jobKey(job), { ...jobs.get(jobKey(job)), ...job });
    }
  }
  return [...jobs.values()];
}

export type TrackerRow = {
  application_id: string;
  title?: string;
  company?: string;
  stage?: string;
  job?: AgentJob;
};

export function trackerFromCards(cards: AgentCard[]): TrackerRow[] {
  const rows: TrackerRow[] = [];
  for (const card of cards) {
    if (card.kind !== "tracker" || !Array.isArray(card.data?.items)) continue;
    for (const item of card.data.items as Record<string, unknown>[]) {
      const jobId = item.job_id || item.external_job_id;
      rows.push({
        application_id: String(item.application_id),
        title: item.title as string | undefined,
        company: item.company as string | undefined,
        stage: item.stage as string | undefined,
        job: jobId
          ? {
              job_id: String(jobId),
              source: item.source === "waterloo_work" ? "waterloo_work" : "public",
              title: item.title as string | undefined,
              company: item.company as string | undefined,
            }
          : undefined,
      });
    }
  }
  return rows;
}

export type InterviewQuestion = {
  id: number | string;
  category_label?: string;
  question: string;
  evaluation_criteria?: string[];
};

export function questionsFromCards(cards: AgentCard[]): InterviewQuestion[] {
  return cards.flatMap((card) =>
    card.kind === "interview_questions" && Array.isArray(card.data?.questions)
      ? (card.data.questions as InterviewQuestion[]).filter((q) => q?.question)
      : [],
  );
}

// Cards carry the tool name ("add_into_tracker"); accept the action name too.
const TRACKER_WRITES = new Set([
  "add_into_tracker",
  "add_to_tracker",
  "update_tracker_stage",
  "remove_from_tracker",
]);

export function cardEffects(cards: AgentCard[]): { applications: boolean; profile: boolean } {
  let applications = false;
  let profile = false;
  for (const card of cards) {
    if (card.kind !== "action_result") continue;
    const action = String(card.data?.action || "");
    if (TRACKER_WRITES.has(action)) applications = true;
    if (action === "update_profile") profile = true;
  }
  return { applications, profile };
}

export function restoreSession(raw: string | null): { sessionId: string | null; sessions: Session[] } {
  try {
    const saved = JSON.parse(raw || "null");
    return {
      sessionId: typeof saved?.sessionId === "string" ? saved.sessionId : null,
      sessions: Array.isArray(saved?.sessions)
        ? saved.sessions.filter(
            (s: Session) => s && typeof s.id === "string" && typeof s.title === "string",
          )
        : [],
    };
  } catch {
    return { sessionId: null, sessions: [] };
  }
}
