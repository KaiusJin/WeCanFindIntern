import { getJson, sendJson } from "../../shared/lib/http";
import type { AiConfig } from "../settings";
import { preferredLanguage } from "../../shared/lib/language";

export type GapItem = {
  skill_key: string;
  display: string;
  kind: string;
  current_level: number;
  target_level: number;
  gap: number;
  weight: number;
  severity: number;
  blocker_status?: "met" | "unmet" | "unknown" | null;
  why_important?: string;
};

export type GapReport = {
  id: string;
  target_kind: "job" | "job_set" | "role_family";
  target: Record<string, unknown>;
  job_refs: Record<string, unknown>[];
  gaps: GapItem[];
  readiness: number;
  wiki_version: number;
  created_at: string;
};

export type PlanTask = {
  id: string;
  plan_id: string;
  gap_keys: string[];
  week_index: number;
  due_date?: string | null;
  title: string;
  detail: string;
  deliverable: string;
  est_hours: number;
  status: "todo" | "doing" | "done" | "skipped";
  completed_at?: string | null;
  note: string;
  sort_order: number;
};

export type GrowthPlan = {
  id: string;
  gap_report_id?: string | null;
  title: string;
  status: "active" | "paused" | "completed" | "abandoned";
  hours_per_week: number;
  start_date: string;
  end_date: string;
  cadence: string;
  created_at: string;
  updated_at: string;
};

export type GrowthPlanDetail = GrowthPlan & { tasks: PlanTask[] };

export type PlanCheckin = {
  id: string;
  plan_id: string;
  week_index: number;
  status: "due" | "done" | "dismissed";
  summary: string;
  created_at: string;
};

export type TodayTasksResponse = {
  date: string;
  tasks: PlanTask[];
  due_checkins: PlanCheckin[];
};

export const listGapReports = () => getJson<GapReport[]>("/api/v1/growth/gap-reports");
export const listGrowthPlans = () => getJson<GrowthPlan[]>("/api/v1/growth/plans");
export const getGrowthPlan = (id: string) =>
  getJson<GrowthPlanDetail>(`/api/v1/growth/plans/${encodeURIComponent(id)}`);
export const getTodayTasks = () => getJson<TodayTasksResponse>("/api/v1/growth/today");
export const listDueCheckins = () =>
  getJson<PlanCheckin[]>("/api/v1/growth/checkins?status=due");
export const patchPlanTask = (
  taskId: string,
  payload: { status?: PlanTask["status"]; note?: string },
) => sendJson<PlanTask>(`/api/v1/growth/tasks/${encodeURIComponent(taskId)}`, "PATCH", payload);

export const startGrowthWorkflow = (
  workflowName: "gap_plan" | "plan_checkin",
  config: AiConfig,
  input: Record<string, unknown>,
) =>
  sendJson<{ turn_id: string; session_id: string }>(
    `/api/v1/agent/workflows/start/${encodeURIComponent(workflowName)}`,
    "POST",
    { ...config, input, language: preferredLanguage() },
  );
