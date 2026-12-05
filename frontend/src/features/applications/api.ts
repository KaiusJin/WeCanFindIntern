import { getJson, request, sendJson } from "../../shared/lib/http";
export type TrackerContract = { stages: Record<string, string>; sources: Record<string, string> };
export const fetchContract = () => getJson<Partial<TrackerContract>>("/api/v1/tracker/contract", { failure: "Could not load Tracker contract" });
import type { Application, ApplicationEvent, ApplicationPage } from "./model";

export type Filters = { query: string; stage: string; sort: string; direction: string };

export function listApplications(filters: Filters, page: number, pageSize: number, signal?: AbortSignal): Promise<ApplicationPage> {
  const params = new URLSearchParams();
  Object.entries(filters).forEach(([key, value]) => value && params.set(key, value));
  params.set("page", String(page));
  params.set("page_size", String(pageSize));
  return getJson(`/api/v1/tracker?${params}`, { signal, failure: "Failed to load applications" });
}

export function exportUrl(filters: Filters): string {
  const params = new URLSearchParams();
  if (filters.query) params.set("query", filters.query);
  if (filters.stage) params.set("stage", filters.stage);
  return `/api/v1/tracker/export.csv?${params}`;
}

export const getApplication = (id: string) =>
  getJson<Application>(`/api/v1/tracker/${encodeURIComponent(id)}`, { failure: "Could not load this application." });

export const createApplication = (payload: object) =>
  sendJson<Application>("/api/v1/tracker", "POST", payload, { failure: "Could not save this application." });

export const updateApplication = (id: string, payload: object, failure = "Could not save this application.") =>
  sendJson<Application>(`/api/v1/tracker/${encodeURIComponent(id)}`, "PATCH", payload, { failure });

export async function deleteApplication(id: string): Promise<void> {
  await request(`/api/v1/tracker/${encodeURIComponent(id)}`, { method: "DELETE", failure: "Could not delete this application." });
}

export const bulkUpdate = (ids: string[], payload: object) =>
  sendJson<unknown>("/api/v1/tracker/bulk", "PATCH", { ids, ...payload }, { failure: "Could not update the selected applications." });

export const bulkDelete = (ids: string[]) =>
  sendJson<unknown>("/api/v1/tracker/bulk", "DELETE", { ids }, { failure: "Could not delete the selected applications." });

export const loadEvents = (id: string) =>
  getJson<ApplicationEvent[]>(`/api/v1/tracker/${encodeURIComponent(id)}/events`, { failure: "Could not load application progress." });

export type PublicBookmark = { job_id: string; application_id: string; stage: string };
export type WaterlooWorksBookmark = { external_job_id: string; application_id: string; stage: string };

export const loadPublicBookmarks = () => getJson<PublicBookmark[]>("/api/v1/tracker/bookmarks");
export const loadWaterlooWorksBookmarks = () => getJson<WaterlooWorksBookmark[]>("/api/v1/tracker/bookmarks/waterlooworks");

export function bookmarkUrl(kind: "public" | "waterlooworks", id: string): string {
  return kind === "public"
    ? `/api/v1/tracker/bookmarks/${encodeURIComponent(id)}`
    : `/api/v1/tracker/bookmarks/waterlooworks/${encodeURIComponent(id)}`;
}

export const addBookmark = (kind: "public" | "waterlooworks", id: string) =>
  sendJson<Application>(bookmarkUrl(kind, id), "PUT", undefined, { failure: "Could not save this job to your tracker." });

export async function removeBookmark(kind: "public" | "waterlooworks", id: string): Promise<void> {
  await request(bookmarkUrl(kind, id), { method: "DELETE", failure: "Could not remove this bookmark." });
}
