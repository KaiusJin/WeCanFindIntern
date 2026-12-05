import { getJson, sendJson } from "../../shared/lib/http";
import type { WaterlooWorksJob } from "../../shared/posting";
import type { SyncStatus } from "./model";

export type WaterlooJobPage = { items: WaterlooWorksJob[]; next_cursor?: string | null; has_more?: boolean; total_count?: number };

export const searchWaterlooJobs = (params: URLSearchParams, signal: AbortSignal) =>
  getJson<WaterlooJobPage>(`/api/v1/waterlooworks/jobs?${params}`, { signal, failure: "Could not load WaterlooWorks jobs." });

export const loadWaterlooJob = (id: string, signal: AbortSignal) =>
  getJson<WaterlooWorksJob>(`/api/v1/waterlooworks/jobs/${encodeURIComponent(id)}`, { signal, failure: "Could not load job details" });

export const loadSyncStatus = () => getJson<SyncStatus>("/api/v1/waterlooworks/status", { failure: "Could not read WaterlooWorks status." });

export type SyncAction = "launch" | "collect" | "applications/sync";
const SYNC_ROUTES: Record<SyncAction, string> = {
  launch: "/api/v1/waterlooworks/launch",
  collect: "/api/v1/waterlooworks/collect",
  "applications/sync": "/api/v1/waterlooworks/applications/sync",
};

export const runSyncAction = (action: SyncAction) =>
  sendJson<SyncStatus>(SYNC_ROUTES[action], "POST", undefined, { timeoutMs: 0, failure: "Could not complete the WaterlooWorks action." });
