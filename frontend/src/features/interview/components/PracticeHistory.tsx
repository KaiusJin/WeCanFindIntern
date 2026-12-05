import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";
import { SecondaryAction } from "../../../shared/career/CareerFields";
import { announceStatus, confirmDecision, showErrorToast } from "../../../shared/ui/feedback";
import { deleteSession, loadHistory, loadSession } from "../api";
import type { SessionDetail, SessionSummary, Trend } from "../model";
import { CriteriaResults } from "./Criteria";

export type PracticeHistoryHandle = { refresh(): void; focus(): void };

function sessionDate(session: SessionSummary): string {
  return new Date(session.created_at).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export const PracticeHistory = forwardRef<PracticeHistoryHandle, { onDeleted: (sessionId: string) => void }>(function PracticeHistory({ onDeleted }, ref) {
  const [trend, setTrend] = useState<Trend | null>(null);
  const [sessions, setSessions] = useState<SessionSummary[] | null>(null);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [detail, setDetail] = useState<SessionDetail | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  const activeRef = useRef<string | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const detailRef = useRef<HTMLDivElement>(null);

  const refresh = useCallback(async () => {
    try {
      const history = await loadHistory();
      setTrend(history.trend);
      setSessions(history.sessions);
    } catch (error) {
      showErrorToast(error, { title: "Practice history unavailable" });
    }
  }, []);

  useImperativeHandle(ref, () => ({
    refresh: () => void refresh(),
    focus: () => {
      heading.current?.focus();
      heading.current?.scrollIntoView({ block: "start" });
    },
  }), [refresh]);

  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => { if (detail) detailRef.current?.focus(); }, [detail]);

  async function open(sessionId: string) {
    activeRef.current = sessionId;
    setActiveId(sessionId);
    try {
      const session = await loadSession(sessionId);
      if (activeRef.current !== sessionId) return;
      setDetail(session);
    } catch (error) {
      if (activeRef.current === sessionId) showErrorToast(error, { title: "Session details unavailable" });
    }
  }

  async function remove(session: SessionSummary) {
    const confirmed = await confirmDecision({
      title: "Delete practice session?",
      message: `The questions, answers, and feedback from ${sessionDate(session)} will be permanently deleted.`,
      confirmLabel: "Delete session",
      destructive: true,
    });
    if (!confirmed || deleting) return;
    setDeleting(session.id);
    try {
      await deleteSession(session.id);
      onDeleted(session.id);
      if (activeRef.current === session.id) {
        activeRef.current = null;
        setActiveId(null);
        setDetail(null);
      }
      announceStatus("Practice session deleted.");
      await refresh();
      if (document.activeElement === document.body) document.getElementById("btn-refresh-history")?.focus();
    } catch (error) {
      showErrorToast(error, { title: "Could not delete session" });
    } finally {
      setDeleting(null);
    }
  }

  const answersByIndex = new Map((detail?.answers || []).map((answer) => [answer.question_index, answer]));
  return (
    <div id="interview-history-card" className="career-card">
      <div className="history-head">
        <h2 id="interview-history-heading" tabIndex={-1} ref={heading}>Practice history</h2>
        <SecondaryAction id="btn-refresh-history" label="Refresh" icon="refresh" onClick={() => void refresh()} />
      </div>
      <div id="interview-trend-summary" className="interview-trend-summary">
        {trend && <>
          <div className="history-stat"><strong>{trend.session_count ?? 0}</strong><span>sessions</span></div>
          <div className="history-stat"><strong>{trend.answer_count ?? 0}</strong><span>answers analyzed</span></div>
          <div className="history-stat"><strong>{trend.answer_count ? trend.average_score : "—"}</strong><span>avg score</span></div>
          <div className="history-stat">
            <strong>{(trend.answered_sessions ?? 0) > 1 ? `${(trend.improvement ?? 0) >= 0 ? "+" : ""}${trend.improvement}` : "—"}</strong>
            <span>vs first session</span>
          </div>
        </>}
      </div>
      <div id="interview-session-list" className="interview-session-list">
        {sessions && !sessions.length && <p className="history-empty">No practice sessions yet — generate questions to start.</p>}
        {sessions?.map((session) => {
          const pct = session.question_count ? Math.round((session.answer_count / session.question_count) * 100) : 0;
          const date = sessionDate(session);
          return (
            <div key={session.id} className="history-row">
              <button className="history-open" type="button" aria-controls="interview-session-detail"
                aria-expanded={activeId === session.id} onClick={() => void open(session.id)}>
                <span className="history-row-main">
                  <span className="history-row-top">
                    <strong>{date}</strong>
                    <span className="tag">{session.provider}</span>
                  </span>
                  <span className="history-progress"><span style={{ width: `${pct}%` }} /></span>
                  <span className="history-progress-label">{session.answer_count}/{session.question_count} answered</span>
                </span>
                <span className="history-row-score">{session.answer_count ? session.avg_score : "—"}<span>/100</span></span>
              </button>
              <button type="button" className="history-delete control-glass" aria-label={`Delete session from ${date}`} title="Delete session"
                disabled={deleting === session.id} onClick={(event) => { event.stopPropagation(); void remove(session); }}>×</button>
            </div>
          );
        })}
      </div>
      <div id="interview-session-detail" role="region" aria-label="Practice session detail" tabIndex={-1} hidden={!detail} ref={detailRef}>
        {detail && <>
          <h4>Session detail</h4>
          <p className="detail-description">{(detail.job_description || "").slice(0, 240)}…</p>
          {(detail.questions || []).map((question, index) => {
            const answer = answersByIndex.get(index);
            return (
              <div key={index} className="interview-detail-answer">
                <strong>Q{index + 1} ({question.category_label || ""}):</strong>{" "}
                {question.question}<br />
                {answer ? <>
                  Score <strong>{answer.score}/100</strong> · {answer.summary || ""}
                  {answer.criteria_results?.length ? <div className="interview-criteria-wrap"><CriteriaResults results={answer.criteria_results} /></div> : null}
                </> : "Not practiced yet"}
              </div>
            );
          })}
        </>}
      </div>
    </div>
  );
});
