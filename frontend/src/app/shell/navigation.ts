import type { TabId } from "../../shared/lib/navigation";

export type NavGroup = { group: string; icon: string; items: readonly (readonly [TabId, string, string])[] };

export const navigation: readonly NavGroup[] = [
  { group: "Public Jobs", icon: "briefcase", items: [["tab-jobs", "LinkedIn / Indeed", "briefcase"]] },
  { group: "WaterlooWorks", icon: "campus", items: [["tab-waterlooworks", "WaterlooWorks", "campus"]] },
  { group: "Manage", icon: "board", items: [["tab-tracker", "Applications", "board"]] },
  {
    group: "Career tools",
    icon: "document",
    items: [
      ["tab-ats-score", "Resume ATS Score", "document"],
      ["tab-ats-match", "Job Match", "target"],
      ["tab-cover-letter", "Cover Letter", "pen"],
      ["tab-interview", "Interview Coach", "mic"],
    ],
  },
  { group: "AI Assistant", icon: "sparkles", items: [["tab-agent", "AI Assistant", "sparkles"]] },
  { group: "Knowledge Wiki", icon: "layers", items: [["tab-knowledge", "Knowledge Wiki", "layers"]] },
  { group: "Growth", icon: "target", items: [["tab-growth", "Growth Plan", "target"]] },
  { group: "Profile", icon: "profile", items: [["tab-profile", "Profile", "profile"]] },
  { group: "Settings", icon: "settings", items: [["tab-settings", "Settings", "settings"]] },
];

export const tabHashes: Record<TabId, string> = {
  "tab-jobs": "public-jobs",
  "tab-heatmap": "public-jobs/map",
  "tab-waterlooworks": "waterlooworks",
  "tab-tracker": "applications",
  "tab-ats-score": "resume-ats",
  "tab-ats-match": "job-match",
  "tab-cover-letter": "cover-letter",
  "tab-interview": "interview-coach",
  "tab-agent": "assistant",
  "tab-knowledge": "knowledge",
  "tab-growth": "growth",
  "tab-profile": "profile",
  "tab-settings": "settings",
};

export const hashTabs = Object.fromEntries(Object.entries(tabHashes).map(([tab, hash]) => [hash, tab])) as Record<string, TabId>;

/** The map is a view of Public Jobs, so the navigation highlights Public Jobs for it. */
export function navTabFor(tab: TabId): TabId {
  return tab === "tab-heatmap" ? "tab-jobs" : tab;
}
