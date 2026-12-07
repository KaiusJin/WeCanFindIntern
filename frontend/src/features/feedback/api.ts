import { getJson, sendJson } from "../../shared/lib/http";
import type { TelemetryEvent } from "../../shared/lib/telemetry";

export type CareerPreferenceItem = {
  key: string;
  value: unknown;
  hard: boolean;
  updated_at?: string | null;
};

export type FeedbackOverride = {
  feature: string;
  value: string;
  action: "pin" | "ban" | "reset";
  created_at?: string | null;
};

export type FeedbackInsights = {
  model_version: number;
  event_count: number;
  computed_at?: string | null;
  affinities: Record<string, Record<string, number>>;
  competitiveness: Record<string, Record<string, number>>;
  overrides: FeedbackOverride[];
};

const EVENTS_URL = "/api/v1/feedback/events";

export const sendTelemetryEvents = (events: TelemetryEvent[]) =>
  sendJson<{ recorded: number }>(EVENTS_URL, "POST", { events });

export const beaconTelemetryEvents = (events: TelemetryEvent[]): boolean => {
  if (typeof navigator !== "undefined" && typeof navigator.sendBeacon === "function") {
    return navigator.sendBeacon(
      EVENTS_URL,
      new Blob([JSON.stringify({ events })], { type: "application/json" }),
    );
  }
  return false;
};

export const getCareerPreferences = () =>
  getJson<{ items: CareerPreferenceItem[] }>("/api/v1/feedback/preferences");

export const updateCareerPreferences = (items: CareerPreferenceItem[]) =>
  sendJson<{ items: CareerPreferenceItem[] }>("/api/v1/feedback/preferences", "PUT", { items });

export const getFeedbackInsights = () => getJson<FeedbackInsights>("/api/v1/feedback/insights");

export const upsertFeedbackOverride = (
  feature: string,
  value: string,
  action: "pin" | "ban" | "reset",
) => sendJson<FeedbackOverride[]>("/api/v1/feedback/overrides", "PUT", { feature, value, action });

export const deleteFeedbackOverride = (feature: string, value: string) =>
  sendJson<{ deleted: boolean }>("/api/v1/feedback/overrides", "DELETE", { feature, value });
