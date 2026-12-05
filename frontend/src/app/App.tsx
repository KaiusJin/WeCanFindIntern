import { useEffect, useLayoutEffect, useState } from "react";
import { activeTab, useActiveTab, type TabId } from "../shared/lib/navigation";
import { FeedbackSheets } from "../shared/ui/FeedbackSheets";
import { tabPages } from "./features";
import { AppChrome } from "./shell/AppChrome";
import { hashTabs, tabHashes } from "./shell/navigation";

const fromHash = () => hashTabs[window.location.hash.slice(1)];

function useHashRouting() {
  // Apply a deep link before the panes render, so the default tab never mounts for it.
  useState(() => {
    const initial = fromHash();
    if (initial) activeTab.set(initial);
  });
  useLayoutEffect(() => {
    const onHashChange = () => {
      const tab = fromHash();
      if (tab) activeTab.set(tab);
    };
    window.addEventListener("hashchange", onHashChange);
    const unsubscribe = activeTab.subscribe(() => {
      const tab = activeTab.get();
      const hash = tabHashes[tab];
      if (hash && window.location.hash.slice(1) !== hash) window.history.replaceState(null, "", `#${hash}`);
      // Popovers belong to the workspace that opened them.
      for (const panel of document.querySelectorAll<HTMLElement>("[data-workspace-popover]:popover-open")) {
        if (panel.dataset.workspacePopover !== tab) panel.hidePopover();
      }
      const main = document.querySelector("#app-main");
      if (main) main.scrollTo({ top: 0, behavior: "instant" });
      else window.scrollTo({ top: 0, behavior: "instant" });
    });
    return () => {
      window.removeEventListener("hashchange", onHashChange);
      unsubscribe();
    };
  }, []);
}

function TabPanes() {
  const current = useActiveTab();
  const [opened, setOpened] = useState<ReadonlySet<TabId>>(() => new Set([current]));
  useEffect(() => {
    setOpened((tabs) => tabs.has(current) ? tabs : new Set([...tabs, current]));
  }, [current]);
  return tabPages.map(({ tab, className, Page }) => {
    const active = tab === current;
    return (
      <div key={tab} id={tab} className={["tab-pane", className, active ? "active" : ""].filter(Boolean).join(" ")} hidden={!active}>
        {(active || opened.has(tab)) && <Page />}
      </div>
    );
  });
}

export function App() {
  useHashRouting();
  return (
    <>
      <AppChrome>
        <TabPanes />
      </AppChrome>
      <FeedbackSheets />
    </>
  );
}
