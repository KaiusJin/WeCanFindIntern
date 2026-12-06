import { useState } from "react";
import { errorMessage } from "../../../shared/lib/http";
import { confirmDecision, showToast } from "../../../shared/ui/feedback";
import type { AgentWorkflow } from "../model";

type ApprovalItem = { id: string; label: string; before?: unknown; after?: unknown };
type QuestionItem = { id: string; text: string; why?: string; optional?: boolean };
type ChoiceItem = { id: string; label: string; detail?: string };

export function InterruptCard({
  workflow,
  disabled,
  onResume,
  onCancel,
}: {
  workflow: AgentWorkflow;
  disabled: boolean;
  onResume: (workflowId: string, interruptId: string, value: Record<string, unknown>) => Promise<void>;
  onCancel: (workflowId: string) => Promise<void>;
}) {
  const waiting = workflow.waiting;
  if (!waiting) return null;

  const { kind, payload, interrupt_id: interruptId } = waiting;

  if (kind === "approval") {
    return (
      <ApprovalInterrupt
        workflow={workflow}
        interruptId={interruptId}
        payload={payload}
        disabled={disabled}
        onResume={onResume}
      />
    );
  }
  if (kind === "questions") {
    return (
      <QuestionsInterrupt
        workflow={workflow}
        interruptId={interruptId}
        payload={payload}
        disabled={disabled}
        onResume={onResume}
        onCancel={onCancel}
      />
    );
  }
  if (kind === "choice") {
    return (
      <ChoiceInterrupt
        workflow={workflow}
        interruptId={interruptId}
        payload={payload}
        disabled={disabled}
        onResume={onResume}
        onCancel={onCancel}
      />
    );
  }

  return (
    <div className="agent-approval-card" data-workflow-id={workflow.id}>
      <div className="agent-approval-title">{workflow.title || workflow.name}</div>
      <div className="agent-approval-preview">
        <pre>{JSON.stringify(payload, null, 2)}</pre>
      </div>
      <div className="agent-approval-actions">
        <button
          type="button"
          className="glass"
          disabled={disabled}
          onClick={() => void onCancel(workflow.id)}
        >
          Cancel
        </button>
      </div>
    </div>
  );
}

function ApprovalInterrupt({
  workflow,
  interruptId,
  payload,
  disabled,
  onResume,
}: {
  workflow: AgentWorkflow;
  interruptId: string;
  payload: Record<string, unknown>;
  disabled: boolean;
  onResume: (workflowId: string, interruptId: string, value: Record<string, unknown>) => Promise<void>;
}) {
  const items = Array.isArray(payload.items) ? (payload.items as ApprovalItem[]) : [];
  const partial = Boolean(payload.partial);
  const title = typeof payload.title === "string" ? payload.title : workflow.title || "Confirm changes";
  const [selected, setSelected] = useState<string[]>(() => items.map((item) => item.id));
  const [busy, setBusy] = useState(false);

  const toggle = (id: string) =>
    setSelected((prev) => (prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]));

  async function submit(approve: boolean) {
    if (busy || disabled) return;
    setBusy(true);
    try {
      const approved = approve ? (partial ? selected : items.map((item) => item.id)) : [];
      if (approve && approved.length > 0) {
        const ok = await confirmDecision({
          title,
          message: items
            .filter((item) => approved.includes(item.id))
            .map((item) => `${item.label}: ${item.before ?? "—"} → ${item.after ?? "—"}`)
            .join("\n"),
          confirmLabel: "Apply",
          destructive: items.some((item) => item.after === "removed"),
        });
        if (!ok) return;
      }
      await onResume(workflow.id, interruptId, {
        approved,
        rejected: items.filter((item) => !approved.includes(item.id)).map((item) => item.id),
      });
    } catch (error) {
      showToast(errorMessage(error, "Could not apply action."), { variant: "error" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="agent-approval-card" data-workflow-id={workflow.id}>
      <div className="agent-approval-title">{title}</div>
      <div className="agent-approval-preview">
        {items.map((item) => (
          <label key={item.id} className="agent-preview-row">
            {partial && (
              <input
                type="checkbox"
                checked={selected.includes(item.id)}
                disabled={disabled || busy}
                onChange={() => toggle(item.id)}
              />
            )}
            <span>
              {item.label}
              {item.before !== undefined || item.after !== undefined
                ? ` — ${String(item.before ?? "—")} → ${String(item.after ?? "—")}`
                : ""}
            </span>
          </label>
        ))}
      </div>
      <div className="agent-approval-actions">
        <button
          type="button"
          className="glass"
          disabled={disabled || busy || (partial && selected.length === 0)}
          onClick={() => void submit(true)}
        >
          Confirm
        </button>
        <button
          type="button"
          className="glass"
          disabled={disabled || busy}
          onClick={() => void submit(false)}
        >
          Decline
        </button>
      </div>
    </div>
  );
}

function QuestionsInterrupt({
  workflow,
  interruptId,
  payload,
  disabled,
  onResume,
  onCancel,
}: {
  workflow: AgentWorkflow;
  interruptId: string;
  payload: Record<string, unknown>;
  disabled: boolean;
  onResume: (workflowId: string, interruptId: string, value: Record<string, unknown>) => Promise<void>;
  onCancel: (workflowId: string) => Promise<void>;
}) {
  const questions = Array.isArray(payload.questions) ? (payload.questions as QuestionItem[]) : [];
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);

  async function submit(skipAll = false) {
    if (busy || disabled) return;
    setBusy(true);
    try {
      const filled: Record<string, string> = {};
      const skipped: string[] = [];
      for (const q of questions) {
        const val = (answers[q.id] || "").trim();
        if (!skipAll && val) filled[q.id] = val;
        else skipped.push(q.id);
      }
      await onResume(workflow.id, interruptId, { answers: filled, skipped });
    } catch (error) {
      showToast(errorMessage(error, "Could not submit answers."), { variant: "error" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="agent-approval-card" data-workflow-id={workflow.id}>
      <div className="agent-approval-title">{workflow.title || "A few quick questions"}</div>
      <div className="agent-approval-preview">
        {questions.map((q) => (
          <div key={q.id} className="agent-preview-row">
            <label htmlFor={`q-${workflow.id}-${q.id}`}>{q.text}</label>
            {q.why && <p className="muted-copy">{q.why}</p>}
            <input
              id={`q-${workflow.id}-${q.id}`}
              className="career-input"
              type="text"
              value={answers[q.id] || ""}
              disabled={disabled || busy}
              placeholder={q.optional ? "Optional" : "Your answer…"}
              onChange={(e) => setAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))}
            />
          </div>
        ))}
      </div>
      <div className="agent-approval-actions">
        <button type="button" className="glass" disabled={disabled || busy} onClick={() => void submit(false)}>
          Continue
        </button>
        <button type="button" className="glass" disabled={disabled || busy} onClick={() => void submit(true)}>
          Skip
        </button>
        <button
          type="button"
          className="glass"
          disabled={disabled || busy}
          onClick={() => void onCancel(workflow.id)}
        >
          Cancel
        </button>
      </div>
    </div>
  );
}

function ChoiceInterrupt({
  workflow,
  interruptId,
  payload,
  disabled,
  onResume,
  onCancel,
}: {
  workflow: AgentWorkflow;
  interruptId: string;
  payload: Record<string, unknown>;
  disabled: boolean;
  onResume: (workflowId: string, interruptId: string, value: Record<string, unknown>) => Promise<void>;
  onCancel: (workflowId: string) => Promise<void>;
}) {
  const options = Array.isArray(payload.options) ? (payload.options as ChoiceItem[]) : [];
  const multi = Boolean(payload.multi);
  const prompt = typeof payload.prompt === "string" ? payload.prompt : workflow.title || "Choose an option";
  const [selected, setSelected] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  const toggle = (id: string) =>
    setSelected((prev) =>
      multi ? (prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]) : [id],
    );

  async function submit() {
    if (busy || disabled || selected.length === 0) return;
    setBusy(true);
    try {
      await onResume(workflow.id, interruptId, { selected });
    } catch (error) {
      showToast(errorMessage(error, "Could not submit choice."), { variant: "error" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="agent-approval-card" data-workflow-id={workflow.id}>
      <div className="agent-approval-title">{prompt}</div>
      <div className="agent-approval-preview">
        {options.map((opt) => (
          <label key={opt.id} className="agent-preview-row">
            <input
              type={multi ? "checkbox" : "radio"}
              name={`choice-${workflow.id}`}
              checked={selected.includes(opt.id)}
              disabled={disabled || busy}
              onChange={() => toggle(opt.id)}
            />
            <span>
              {opt.label}
              {opt.detail ? ` — ${opt.detail}` : ""}
            </span>
          </label>
        ))}
      </div>
      <div className="agent-approval-actions">
        <button
          type="button"
          className="glass"
          disabled={disabled || busy || selected.length === 0}
          onClick={() => void submit()}
        >
          Continue
        </button>
        <button
          type="button"
          className="glass"
          disabled={disabled || busy}
          onClick={() => void onCancel(workflow.id)}
        >
          Cancel
        </button>
      </div>
    </div>
  );
}
