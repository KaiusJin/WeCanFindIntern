// The desktop app syncs public jobs in the background. Show its state, and
// refresh the list when a sync finishes.
import { useEffect, useRef, useState } from "react";
import { desktopBridge } from "../../shared/lib/desktop";
import { jobSyncStatusView } from "./model";

const POLL_INTERVAL_MS = 5000;

export function useDesktopJobSync({ onFinished, onFailed }: { onFinished: () => void; onFailed: (message?: string) => void }) {
  const [view, setView] = useState<ReturnType<typeof jobSyncStatusView> | null>(null);
  const latest = useRef({ onFinished, onFailed });
  latest.current = { onFinished, onFailed };

  useEffect(() => {
    const desktop = desktopBridge();
    if (!desktop?.getSyncStatus) return;
    let previousRunning: boolean | null = null;
    let lastFinishedAt: string | null = null;
    let polling = false;
    let stopped = false;

    async function poll() {
      if (polling || stopped || document.visibilityState === "hidden") return;
      polling = true;
      try {
        const sync = (await desktop!.getSyncStatus!())?.sync;
        if (!sync || stopped) return;
        const next = jobSyncStatusView(sync);
        setView(next);
        const finishedAt = sync.last_finished_at || null;
        const completedTransition = previousRunning === true && sync.running === false;
        const completedWhileHidden = Boolean(previousRunning !== null && finishedAt && finishedAt !== lastFinishedAt);
        previousRunning = Boolean(sync.running);
        lastFinishedAt = finishedAt || lastFinishedAt;
        if (completedTransition || completedWhileHidden) {
          if (next.state === "failed") latest.current.onFailed(next.title);
          else latest.current.onFinished();
        }
      } catch (error) {
        console.warn("Desktop job sync status unavailable:", error);
      } finally {
        polling = false;
      }
    }

    const timer = setInterval(poll, POLL_INTERVAL_MS);
    const onVisibility = () => { if (document.visibilityState === "visible") void poll(); };
    document.addEventListener("visibilitychange", onVisibility);
    void poll();
    return () => {
      stopped = true;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);

  return view;
}
