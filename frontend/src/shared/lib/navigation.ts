// Which workspace tab is showing. The app shell owns the URL hash and the tab panes;
// features only read the current tab or ask to move to another one.
import { useEffect, useRef } from "react";
import { createStore, useStore } from "./store";

export type TabId =
  | "tab-jobs" | "tab-heatmap" | "tab-waterlooworks" | "tab-tracker"
  | "tab-ats-score" | "tab-ats-match" | "tab-cover-letter" | "tab-interview"
  | "tab-agent" | "tab-knowledge" | "tab-growth" | "tab-profile" | "tab-settings";

export const activeTab = createStore<TabId>("tab-jobs");

export function navigate(tab: TabId): void {
  activeTab.set(tab);
}

export function useActiveTab(): TabId {
  return useStore(activeTab);
}

/** Run `callback` whenever the user leaves `tab`. */
export function useTabLeave(tab: TabId, callback: () => void): void {
  const latest = useRef(callback);
  latest.current = callback;
  useEffect(() => {
    let previous = activeTab.get();
    return activeTab.subscribe(() => {
      const next = activeTab.get();
      if (previous === tab && next !== tab) latest.current();
      previous = next;
    });
  }, [tab]);
}

/** Run `callback` every time `tab` becomes active (and once on mount if it already is). */
export function useTabEnter(tab: TabId, callback: () => void): void {
  const latest = useRef(callback);
  latest.current = callback;
  useEffect(() => {
    let previous = activeTab.get();
    if (previous === tab) latest.current();
    return activeTab.subscribe(() => {
      const next = activeTab.get();
      if (next === tab && previous !== tab) latest.current();
      previous = next;
    });
  }, [tab]);
}
