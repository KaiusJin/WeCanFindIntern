import { GlassButton } from "@zakisheriff/liquid-glass";
import { useState } from "react";
import { renderMarkdown } from "../../../shared/lib/markdown";
import { errorMessage } from "../../../shared/lib/http";
import { confirmDecision, showToast } from "../../../shared/ui/feedback";
import { Icon } from "../../../shared/ui/Icon";
import { BookmarkButton } from "../../applications";
import { approvalPreview, jobKey, recommendations, type AgentJob, type Approval, type ChatMessage } from "../model";

const SUGGESTIONS = [
  ["target", "Match my profile", "Recommend internships that match my profile"],
  ["board", "Review applications", "Show me the jobs currently in my Tracker"],
  ["pin", "Find Toronto internships", "Find software engineering internships in Toronto"],
] as const;
export function Welcome({ onPrompt }: { onPrompt: (prompt: string) => void }) {
  return <div className="agent-welcome"><span className="assistant-mark" aria-hidden="true"><Icon name="sparkles" /></span>
    <h2>What are you working on?</h2><div className="agent-suggestion-list">
      {SUGGESTIONS.map(([icon, title, prompt]) => <GlassButton key={icon} type="button" size="sm" onClick={() => onPrompt(prompt)}><Icon name={icon} /><span>{title}</span><Icon name="arrow-up-right" /></GlassButton>)}
    </div></div>;
}

export function MessageView({ message, onView }: { message: ChatMessage; onView: (job: AgentJob, trigger: HTMLButtonElement) => void }) {
  const jobs = recommendations(message.calls);
  return <>
    {(message.content || message.thinking || message.stopped) && <div className={`agent-message agent-${message.role}`}>
      <div className={`agent-bubble${message.thinking ? " agent-thinking" : ""}`}>
        {message.thinking ? "Thinking…" : message.role === "user" ? <span style={{ whiteSpace: "pre-wrap" }}>{message.content}</span> : <div dangerouslySetInnerHTML={{ __html: renderMarkdown(message.content) }} />}
        {message.stopped && <p className="md-p agent-stopped">⏹ Stopped.</p>}
      </div></div>}
    {jobs.length > 0 && <div className="agent-recommendation-grid">{jobs.map((job) => {
      const score = job.match_score ?? job.fit_score;
      return <article key={jobKey(job)} className="agent-recommendation-card">
        <div className="agent-job-card-head"><div className="agent-job-card-tags"><span className="tag">{job.source === "waterloo_work" ? "WaterlooWorks" : "Job Board"}</span>{score != null && <span className="agent-job-score">{score}% match</span>}</div>
          <div className="agent-job-card-tools"><BookmarkButton kind={job.source === "waterloo_work" ? "waterlooworks" : "public"} id={job.job_id} />
            <button className="glass job-view-btn" type="button" title="View job details" aria-label={`View ${job.title || "job"} details`} onClick={(event) => onView(job, event.currentTarget)}><Icon name="arrow-up-right" /></button></div></div>
        <h4>{job.title || "Untitled role"}</h4><p className="agent-job-card-meta">{[job.company || job.company_name || "Company not specified", job.location_text || job.location].filter(Boolean).join(" · ")}</p>
        {job.application_deadline && <span className="agent-job-deadline">Due {job.application_deadline}</span>}
        {!!job.matched_skills?.length && <div className="agent-job-skills">{job.matched_skills.slice(0, 4).map((skill) => <span key={skill} className="tag">{skill}</span>)}</div>}
      </article>;
    })}</div>}
  </>;
}

export function ApprovalCard({ approval, disabled, onDecide }: { approval: Approval; disabled: boolean; onDecide: (id: string, approved: boolean) => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const preview = approvalPreview(approval.preview);
  async function decide(approved: boolean) {
    if (busy || disabled) return;
    setBusy(true);
    try {
      if (approved && !await confirmDecision({ title: "Apply this assistant action?", message: [preview.title, ...preview.rows].join("\n"), confirmLabel: "Apply action", destructive: ["remove_from_tracker", "remove_interested"].includes(approval.tool_name) })) return;
      await onDecide(approval.id, approved);
    } catch (error) { showToast(errorMessage(error, "Agent action failed."), { variant: "error" }); }
    finally { setBusy(false); }
  }
  return <div className="agent-approval-card" data-agent-approval-id={approval.id}>
    <div className="agent-approval-title">Confirm action · {approval.tool_name}</div>
    <div className="agent-approval-preview"><h4>{preview.title}</h4>{preview.rows.map((row, i) => <div key={i} className="agent-preview-row">{row}</div>)}</div>
    <div className="agent-approval-actions"><button type="button" className="glass" disabled={disabled || busy} onClick={() => void decide(true)}>Review action</button><button type="button" className="glass" disabled={disabled || busy} onClick={() => void decide(false)}>Decline</button></div>
  </div>;
}
