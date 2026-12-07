import { GlassButton } from "@zakisheriff/liquid-glass";
import { renderMarkdown } from "../../../shared/lib/markdown";
import { Icon } from "../../../shared/ui/Icon";
import { BookmarkButton } from "../../applications";
import {
  jobKey,
  jobsFromCards,
  questionsFromCards,
  trackerFromCards,
  type AgentJob,
  type ChatMessage,
} from "../model";

const STAGES: Record<string, string> = {
  interested: "Interested",
  applied: "Applied",
  interview: "Interview",
  offer: "Offer",
  rejected: "Rejected",
};

const SUGGESTIONS = [
  ["target", "Match my profile", "Recommend internships that match my profile"],
  ["board", "Review applications", "Show me the jobs currently in my Tracker"],
  ["pin", "Find Toronto internships", "Find software engineering internships in Toronto"],
] as const;

export function Welcome({ onPrompt }: { onPrompt: (prompt: string) => void }) {
  return (
    <div className="agent-welcome">
      <span className="assistant-mark" aria-hidden="true">
        <Icon name="sparkles" />
      </span>
      <h2>What are you working on?</h2>
      <div className="agent-suggestion-list">
        {SUGGESTIONS.map(([icon, title, prompt]) => (
          <GlassButton key={icon} type="button" size="sm" onClick={() => onPrompt(prompt)}>
            <Icon name={icon} />
            <span>{title}</span>
            <Icon name="arrow-up-right" />
          </GlassButton>
        ))}
      </div>
    </div>
  );
}

export function MessageView({
  message,
  onView,
}: {
  message: ChatMessage;
  onView: (job: AgentJob, trigger: HTMLButtonElement) => void;
}) {
  const jobs = jobsFromCards(message.cards);
  const tracker = trackerFromCards(message.cards);
  const questions = questionsFromCards(message.cards);
  return (
    <>
      {(message.content || message.thinking || message.stopped) && (
        <div className={`agent-message agent-${message.role}`}>
          <div className={`agent-bubble${message.thinking ? " agent-thinking" : ""}`}>
            {message.thinking ? (
              "Thinking…"
            ) : message.role === "user" ? (
              <span style={{ whiteSpace: "pre-wrap" }}>{message.content}</span>
            ) : (
              <div dangerouslySetInnerHTML={{ __html: renderMarkdown(message.content) }} />
            )}
            {message.stopped && <p className="md-p agent-stopped">⏹ Stopped.</p>}
          </div>
        </div>
      )}
      {tracker.length > 0 && (
        <ul className="agent-tracker-list">
          {tracker.map((row) => (
            <li key={row.application_id}>
              <span className="tag">{STAGES[row.stage || ""] || row.stage}</span>
              <span className="agent-tracker-name">
                <strong>{row.title || "Untitled role"}</strong>
                {row.company && <span> · {row.company}</span>}
              </span>
              {row.job && (
                <button
                  className="glass job-view-btn"
                  type="button"
                  title="View job details"
                  aria-label={`View ${row.title || "job"} details`}
                  onClick={(event) => onView(row.job!, event.currentTarget)}
                >
                  <Icon name="arrow-up-right" />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {questions.length > 0 && (
        <div className="agent-question-list">
          {questions.map((question, index) => (
            <details key={question.id ?? index} open={index === 0}>
              <summary>
                {question.category_label && <span className="tag">{question.category_label}</span>}
                <span>{question.question}</span>
              </summary>
              {!!question.evaluation_criteria?.length && (
                <ul>
                  {question.evaluation_criteria.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              )}
            </details>
          ))}
        </div>
      )}
      {jobs.length > 0 && (
        <div className="agent-recommendation-grid">
          {jobs.map((job) => {
            const score = job.match_score ?? job.fit_score;
            return (
              <article key={jobKey(job)} className="agent-recommendation-card">
                <div className="agent-job-card-head">
                  <div className="agent-job-card-tags">
                    <span className="tag">
                      {job.source === "waterloo_work" ? "WaterlooWorks" : "Job Board"}
                    </span>
                    {score != null && <span className="agent-job-score">{score}% match</span>}
                    {job.band && <span className="tag">{job.band}</span>}
                    {job.exploration && <span className="tag">Explore</span>}
                  </div>
                  <div className="agent-job-card-tools">
                    <BookmarkButton
                      kind={job.source === "waterloo_work" ? "waterlooworks" : "public"}
                      id={job.job_id}
                    />
                    <button
                      className="glass job-view-btn"
                      type="button"
                      title="View job details"
                      aria-label={`View ${job.title || "job"} details`}
                      onClick={(event) => onView(job, event.currentTarget)}
                    >
                      <Icon name="arrow-up-right" />
                    </button>
                  </div>
                </div>
                <h4>{job.title || "Untitled role"}</h4>
                <p className="agent-job-card-meta">
                  {[
                    job.company || job.company_name || "Company not specified",
                    job.location_text || job.location,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
                {job.application_deadline && (
                  <span className="agent-job-deadline">Due {job.application_deadline}</span>
                )}
                {!!job.reasons?.length && (
                  <p className="agent-job-card-meta">{job.reasons.slice(0, 2).join(" · ")}</p>
                )}
                {!!job.matched_skills?.length && (
                  <div className="agent-job-skills">
                    {job.matched_skills.slice(0, 4).map((skill) => (
                      <span key={skill} className="tag">
                        {skill}
                      </span>
                    ))}
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </>
  );
}
