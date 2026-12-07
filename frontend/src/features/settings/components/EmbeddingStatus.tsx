import { useEffect, useState } from "react";
import { getEmbeddingStatus, type EmbeddingStatus } from "../api";

const POLL_MS = 3000;

function label(status: EmbeddingStatus): string {
  switch (status.state) {
    case "ready":
      return "Index up to date";
    case "indexing":
      return "Indexing jobs…";
    case "error":
      return "Embedding is failing — retrying every 30 seconds";
    case "not_configured":
      return "Save an embedding model to start indexing";
    default:
      return "Indexing status unavailable";
  }
}

/** Live progress of job indexing with the saved embedding model. */
export function EmbeddingStatusPanel({ active }: { active: boolean }) {
  const [status, setStatus] = useState<EmbeddingStatus | null>(null);

  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    let timer: number | undefined;
    const load = async () => {
      try {
        setStatus(await getEmbeddingStatus(controller.signal));
      } catch {
        if (!controller.signal.aborted) setStatus({ state: "unavailable" });
      }
      if (!controller.signal.aborted) timer = window.setTimeout(load, POLL_MS);
    };
    void load();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [active]);

  if (!status) return null;
  const total = status.documents ?? 0;
  const done = Math.min(status.embedded ?? 0, total);
  const percent = total ? Math.floor((done / total) * 100) : 0;
  return (
    <section className={`embedding-status embedding-status-${status.state}`} aria-live="polite">
      <div className="embedding-status-head">
        <strong>{label(status)}</strong>
        {total > 0 && (
          <span>
            {done.toLocaleString()} / {total.toLocaleString()} jobs · {percent}%
          </span>
        )}
      </div>
      {total > 0 && (
        <div className="embedding-status-bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
          <span style={{ width: `${percent}%` }} />
        </div>
      )}
      {!!status.queued && <p className="field-hint">{status.queued.toLocaleString()} new jobs waiting</p>}
      {status.state === "error" && status.last_error && <p className="embedding-status-error">{status.last_error}</p>}
    </section>
  );
}
