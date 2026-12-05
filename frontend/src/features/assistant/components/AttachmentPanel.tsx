import { GlassButton, GlassInput } from "@zakisheriff/liquid-glass";
import { useEffect, useRef, useState } from "react";
import type { JobContext } from "../../../shared/events";
import { errorMessage, isAbort } from "../../../shared/lib/http";
import { showToast } from "../../../shared/ui/feedback";
import { Icon } from "../../../shared/ui/Icon";
import { loadAttachment, searchAttachments } from "../jobs";
import { contextKey, jobKey, type AgentJob } from "../model";

export function AttachmentPanel({ attached, currentJob, onAttach, onDetach, onClose }: {
  attached: JobContext[]; currentJob: JobContext | null; onAttach: (job: JobContext) => void; onDetach: (key: string) => void; onClose: () => void;
}) {
  const [query, setQuery] = useState("");
  const [jobs, setJobs] = useState<AgentJob[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("Loading recent jobs…");
  const [adding, setAdding] = useState<string[]>([]);
  const search = useRef<AbortController | null>(null);
  const attachments = useRef(new AbortController());
  const root = useRef<HTMLElement>(null);
  async function runSearch(text: string) {
    search.current?.abort();
    const controller = new AbortController(); search.current = controller;
    setBusy(true); setJobs([]); setMessage("Searching Job Board and WaterlooWorks…");
    try {
      const result = await searchAttachments(text, controller.signal);
      if (controller.signal.aborted) return;
      setJobs(result.jobs);
      setMessage(result.unavailable ? "No results loaded. Both job sources were unavailable." : "No matching jobs found.");
    } finally { if (!controller.signal.aborted) setBusy(false); }
  }
  useEffect(() => {
    void runSearch("");
    root.current?.querySelector<HTMLInputElement>("input")?.focus();
    return () => { search.current?.abort(); attachments.current.abort(); };
  }, []);
  async function add(job: AgentJob) {
    const key = jobKey(job);
    setAdding((previous) => [...previous, key]);
    try {
      const context = await loadAttachment(job, attachments.current.signal);
      if (!attachments.current.signal.aborted) onAttach(context);
    } catch (error) { if (!isAbort(error)) showToast(errorMessage(error, "Job could not be attached."), { variant: "error" }); }
    finally { setAdding((previous) => previous.filter((item) => item !== key)); }
  }
  const keys = new Set(attached.map(contextKey));
  const visible = [...attached.map((job) => ({ job_id: job.id, source: job.source, title: job.title, company: job.company, location: job.location })), ...jobs.filter((job) => !keys.has(jobKey(job)))];
  return <aside ref={root} id="agent-attach-dialog" className="assistant-side-panel" aria-labelledby="agent-attach-title">
    <header className="assistant-panel-header"><h2 id="agent-attach-title">Attach jobs</h2><GlassButton id="close-agent-attach-dialog" size="sm" icon={<Icon name="close" />} aria-label="Close Attach jobs" onClick={onClose} /></header>
    <p className="assistant-panel-description">Add up to 5 roles to this conversation.</p>
    <div className="assistant-panel-content">
      {currentJob && !keys.has(contextKey(currentJob)) && <div id="agent-current-job-option" className="agent-current-job-option"><p>Currently viewed job</p><div className="agent-attach-result"><div className="agent-attach-result-copy"><strong>{currentJob.title}</strong><span>{currentJob.company}</span></div><button type="button" className="glass agent-attach-result-action" aria-label="Attach current job" onClick={() => onAttach(currentJob)}>+</button></div></div>}
      <div className="agent-attach-search-section"><form id="agent-attach-search-form" className="agent-attach-search" onSubmit={(event) => { event.preventDefault(); void runSearch(query); }}>
        <GlassInput id="agent-attach-query" type="search" label="Find a role" aria-label="Find a role" placeholder="Title, company, skill, or job ID" autoComplete="off" value={query} onChange={(event) => setQuery(event.currentTarget.value)} />
        <GlassButton id="agent-attach-search-button" variant="tinted" type="submit" disabled={busy}>{busy ? "Searching…" : "Search"}</GlassButton>
      </form></div><div className="agent-attach-results-heading"><strong>Available roles</strong></div>
      <div id="agent-attach-results" className="agent-attach-results" aria-live="polite" role="list">
        {!visible.length && <p className="muted-copy">{message}</p>}
        {visible.map((job) => { const key = jobKey(job); const selected = keys.has(key); return <div key={key} className="agent-attach-result" role="listitem">
          <div className="agent-attach-result-copy"><div className="agent-attach-result-title-row"><strong>{job.title || "Untitled role"}</strong><span className="agent-attach-result-arrow" aria-hidden="true">↗</span></div><span className="agent-attach-result-meta"><span className="tag">{job.source === "waterloo_work" ? "WaterlooWorks" : "Job Board"}</span><span className="agent-attach-result-meta-text">{[job.company, job.location].filter(Boolean).join(" · ") || "Company not specified"}</span></span></div>
          <button type="button" className="glass agent-attach-result-action" disabled={adding.includes(key)} aria-label={`${selected ? "Detach" : "Attach"} ${job.title || "job"}`} onClick={() => selected ? onDetach(key) : void add(job)}>{adding.includes(key) ? "…" : selected ? "✓" : "+"}</button>
        </div>; })}
      </div></div><div className="assistant-panel-actions"><GlassButton id="done-agent-attach-dialog" size="sm" onClick={onClose}>Done</GlassButton></div>
  </aside>;
}
