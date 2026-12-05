import { useCallback, useRef, useState } from "react";
import { validateAiConfig } from "../../settings";
import { showToast } from "../../../shared/ui/feedback";
import { requestCommentary } from "../api";
import type { BreakdownItem, Commentary } from "../model";

export function Breakdown({ id, items = [] }: { id: string; items?: BreakdownItem[] }) {
  return (
    <div id={id} className="ats-breakdown-list">
      {items.map((item, index) => {
        const maximum = Number(item.maximum || 0);
        const earned = Number(item.earned || 0);
        const percentage = maximum ? Math.round((earned / maximum) * 100) : 0;
        const score = item.status === "unavailable" ? "Not assessed" : `${earned}/${maximum}`;
        const attention = ({ warning: "Review", fail: "Needs attention" } as Record<string, string>)[item.status];
        return (
          <article key={index} className={`ats-breakdown-item ats-${item.status}`}>
            <div className="ats-breakdown-head"><strong>{item.label}</strong><span>{attention ? `${attention} · ` : ""}{score}</span></div>
            <div className="ats-breakdown-track"><span style={{ width: `${Math.max(0, Math.min(100, percentage))}%` }} /></div>
            <p>{(item.evidence || []).join(" · ")}</p>
          </article>
        );
      })}
    </div>
  );
}

export function BulletList({ id, items }: { id?: string; items: string[] }) {
  return <ul id={id} className="career-bullet-list">{items.map((item, index) => <li key={index}>{item}</li>)}</ul>;
}

type CommentaryState = { status: string | null; commentary: Commentary | null };

/** Optional AI commentary on a deterministic report. Newer reports make older requests irrelevant. */
export function useCommentary(kind: "score" | "match") {
  const [state, setState] = useState<CommentaryState>({ status: null, commentary: null });
  const request = useRef(0);

  const invalidate = useCallback(() => {
    request.current += 1;
    setState({ status: null, commentary: null });
  }, []);

  const generate = useCallback(async (payload: Record<string, unknown>) => {
    const current = ++request.current;
    const unavailable = (message: string, variant: "error" | "info" = "error") => {
      setState({ status: null, commentary: null });
      showToast(message, { variant });
    };
    let config;
    try {
      config = validateAiConfig();
    } catch (error) {
      if (current === request.current) unavailable((error as Error).message, "info");
      return;
    }
    setState({ status: "Generating personalized AI feedback…", commentary: null });
    try {
      const response = await requestCommentary(kind, payload, config);
      if (current !== request.current) return;
      if (!response.ok || !response.commentary) {
        unavailable(response.error || "AI feedback could not be generated right now.");
        return;
      }
      setState({ status: null, commentary: response.commentary });
    } catch (error) {
      if (current === request.current) unavailable((error as Error).message || "AI feedback could not be generated right now.");
    }
  }, [kind]);

  return { ...state, generate, invalidate };
}

export function AiFeedback({ prefix, status, commentary }: { prefix: string; status: string | null; commentary: Commentary | null }) {
  const strengths = commentary?.strengths || [];
  return (
    <div className="report-block" hidden={!status && !commentary}>
      <h3>AI feedback</h3>
      <p id={`${prefix}-ai-status`} className="muted-copy" role="status" hidden={!status}>{status}</p>
      <div id={`${prefix}-ai-result`} className="ats-ai-feedback" hidden={!commentary}>
        <p id={`${prefix}-ai-summary`} className="score-summary-text">{commentary?.summary}</p>
        <div id={`${prefix}-ai-strengths-block`} className="ats-ai-feedback-group" hidden={!strengths.length}>
          <strong>Strengths</strong>
          <BulletList id={`${prefix}-ai-strengths`} items={strengths} />
        </div>
        <div className="ats-ai-feedback-group">
          <strong>Priority improvements</strong>
          <BulletList id={`${prefix}-ai-improvements`} items={commentary?.improvements || []} />
        </div>
      </div>
    </div>
  );
}
