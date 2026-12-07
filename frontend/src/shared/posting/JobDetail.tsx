import { GlassMenu } from "@zakisheriff/liquid-glass";
import { useEffect, type ReactNode } from "react";
import type { CareerTarget } from "../events";
import { skillLabel } from "../lib/format";
import { renderMarkdown } from "../lib/markdown";
import { trackEvent, type DismissReason, type TelemetrySurface } from "../lib/telemetry";
import { showToast } from "../ui/feedback";
import { handleGlassMenuKey } from "../ui/glass-menu-keyboard";
import { Icon } from "../ui/Icon";
import { applyLinks, detailFields, postingId, type Posting } from "./model";

const DISMISS_REASONS: [DismissReason, string][] = [
  ["role", "Wrong role / stack"],
  ["location", "Location doesn't fit"],
  ["seniority", "Seniority mismatch"],
  ["company", "Not interested in company"],
  ["work_mode", "Work mode mismatch"],
  ["other", "Other reason"],
];

const TOOLS: [CareerTarget, string, string][] = [
  ["resume-match", "Job Match", "target"],
  ["interview", "Mock Interview", "mic"],
  ["cover-letter", "Cover Letter", "pen"],
  ["assistant", "Ask AI Assistant", "sparkles"],
];

function PostingMenu({ label, className, items }: { label: string; className?: string; items: { label: string; icon: ReactNode; onSelect: () => void }[] }) {
  return (
    <span className={className ? `posting-menu ${className}` : "posting-menu"} onKeyDown={handleGlassMenuKey}>
      <GlassMenu align="start" size="sm" width={260} aria-label={label} icon={<><span>{label}</span><Icon name="chevron-down" /></>}
        items={items} />
    </span>
  );
}

function ApplyAction({ posting }: { posting: Posting }) {
  const links = applyLinks(posting);
  if (!links.length) return null;
  if (links.length === 1) return <a className="primary-button" href={links[0].href} target="_blank" rel="noreferrer">Apply ↗</a>;
  return (
    <PostingMenu label="Apply" className="posting-apply-menu" items={links.map((url) => ({
      label: `${url.hostname.replace(/^www\./, "") || url.pathname} ↗`,
      icon: <Icon name="arrow-up-right" />,
      onSelect: () => window.open(url.href, "_blank", "noreferrer"),
    }))} />
  );
}

export function JobDetail({
  posting,
  bookmark,
  onSendTo,
  surface,
}: {
  posting: Posting;
  bookmark: ReactNode;
  onSendTo: (target: CareerTarget) => void;
  surface?: TelemetrySurface;
}) {
  const jobId = postingId(posting);
  const jobSource = posting.kind === "waterlooworks" ? "waterloo_work" : "public";
  const resolvedSurface: TelemetrySurface =
    surface || (posting.kind === "waterlooworks" ? "waterlooworks_board" : "jobs_board");

  useEffect(() => {
    const openedAt = Date.now();
    trackEvent({ event_type: "open", job_source: jobSource, job_id: jobId, surface: resolvedSurface });
    return () => {
      const dwellMs = Date.now() - openedAt;
      if (dwellMs >= 3000) {
        trackEvent({
          event_type: "dwell",
          job_source: jobSource,
          job_id: jobId,
          surface: resolvedSurface,
          dwell_ms: dwellMs,
        });
      }
    };
  }, [jobId, jobSource, resolvedSurface]);

  const fields = detailFields(posting);
  const skills = fields.skills.map(skillLabel).filter(Boolean).join(", ");
  const description = posting.job.description ? renderMarkdown(posting.job.description) : "<p>No detailed description is available for this job.</p>";
  return (
    <article className="posting-document">
      <header className="posting-masthead">
        <div className="posting-employer">
          <strong>{fields.company || "Company not specified"}</strong>{fields.eyebrow && <span>{fields.eyebrow}</span>}
        </div>
        <h2>{posting.job.title}</h2>
        {fields.meta && <p className="posting-date">{fields.meta}</p>}
      </header>
      <div className="job-ai-actions posting-actions">
        <span className="posting-actions-material glass" aria-hidden="true" />
        <ApplyAction posting={posting} />
        <PostingMenu label="Career tools" items={TOOLS.map(([target, label, icon]) => ({
          label,
          icon: <Icon name={icon} />,
          onSelect: () => onSendTo(target),
        }))} />
        {bookmark}
        <PostingMenu
          label="Not interested"
          items={DISMISS_REASONS.map(([reason, label]) => ({
            label,
            icon: <Icon name="close" />,
            onSelect: () => {
              trackEvent({
                event_type: "dismiss",
                job_source: jobSource,
                job_id: jobId,
                surface: resolvedSurface,
                reason,
              });
              showToast("Feedback recorded. We'll show fewer roles like this.", { variant: "info" });
            },
          }))}
        />
      </div>
      <dl className="posting-facts">
        {fields.facts.map((fact) => <div key={fact.label}><dt>{fact.label}</dt><dd>{fact.value || "Not specified"}</dd></div>)}
      </dl>
      <section className="posting-body">
        <h3>Job description</h3>
        <div className="detail-description" dangerouslySetInnerHTML={{ __html: description }} />
      </section>
      {skills && <section className="posting-skills"><h3>Skills</h3><p>{skills}</p></section>}
    </article>
  );
}
