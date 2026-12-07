import { GlassButton, GlassCard } from "@zakisheriff/liquid-glass";
import { useEffect, useRef, useState } from "react";
import { emit, type JobContext } from "../../shared/events";
import { errorMessage } from "../../shared/lib/http";
import { useActiveTab, useTabLeave } from "../../shared/lib/navigation";
import { useStore } from "../../shared/lib/store";
import { activeJobContext, JobDetail, jobContext, postingId, type Posting } from "../../shared/posting";
import { announceStatus, confirmDecision, showToast } from "../../shared/ui/feedback";
import { Icon } from "../../shared/ui/Icon";
import { BookmarkButton, refreshBookmarks } from "../applications";
import { requireAiConfig } from "../settings";
import { AttachmentPanel } from "./components/AttachmentPanel";
import { MessageView, Welcome } from "./components/Conversation";
import { InterruptCard } from "./components/InterruptCard";
import { createAssistantController } from "./controller";
import { loadPosting } from "./jobs";
import { cardEffects, type AgentJob, type Session } from "./model";
import { incomingJob, incomingSession } from "./store";

type Panel = "attach" | "job" | null;

export function AssistantPage() {
  const [controller] = useState(() =>
    createAssistantController({
      storage: (() => {
        try {
          return localStorage;
        } catch {
          return undefined;
        }
      })(),
      error: (message) => showToast(message, { variant: "error" }),
      effects: (cards) => {
        const effects = cardEffects(cards);
        if (effects.applications) emit("applications:changed");
        if (effects.profile) emit("profile:changed");
      },
    }),
  );
  const state = useStore(controller.store);
  const incoming = useStore(incomingJob);
  const openSession = useStore(incomingSession);
  const currentJob = useStore(activeJobContext);
  const active = useActiveTab() === "tab-agent";
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  const [panel, setPanel] = useState<Panel>(null);
  const [posting, setPosting] = useState<Posting | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const history = useRef<HTMLDetailsElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const form = useRef<HTMLFormElement>(null);
  const chat = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLElement | null>(null);
  const detailRequest = useRef<AbortController | null>(null);

  useEffect(() => {
    controller.start();
    void refreshBookmarks().catch(() => {});
    return () => {
      controller.dispose();
      detailRequest.current?.abort();
    };
  }, [controller]);

  function attach(job: JobContext) {
    try {
      controller.attach(job);
    } catch (err) {
      showToast(errorMessage(err), { variant: "info" });
    }
  }

  useEffect(() => {
    if (!openSession) return;
    incomingSession.set(null);
    void controller.refreshHistory();
    void controller.select(openSession);
  }, [openSession, controller]);

  useEffect(() => {
    if (!incoming) return;
    attach(incoming);
    incomingJob.set(null);
    input.current?.focus();
  }, [incoming]);

  useEffect(() => {
    chat.current?.scrollTo({ top: chat.current.scrollHeight });
  }, [state.messages, state.workflows]);

  useEffect(() => {
    const resize = () => {
      if (input.current) {
        input.current.style.height = "auto";
        input.current.style.height = `${Math.min(input.current.scrollHeight, 150)}px`;
      }
    };
    resize();
    const observer = new ResizeObserver(resize);
    if (form.current) observer.observe(form.current);
    return () => observer.disconnect();
  }, [draft]);

  function closePanel(restoreFocus = true) {
    detailRequest.current?.abort();
    setPanel(null);
    if (restoreFocus) trigger.current?.focus();
  }

  function openPanel(next: Exclude<Panel, null>, source: HTMLElement) {
    if (panel === next && next !== "job") {
      closePanel();
      return;
    }
    detailRequest.current?.abort();
    trigger.current = source;
    setPanel(next);
    setHistoryOpen(false);
  }

  useTabLeave("tab-agent", () => closePanel(false));

  useEffect(() => {
    if (!active) return;
    const click = (event: globalThis.MouseEvent) => {
      if (
        historyOpen &&
        !history.current?.contains(event.target as Node) &&
        !(event.target as Element).closest("dialog")
      ) {
        setHistoryOpen(false);
      }
    };
    const escape = (event: globalThis.KeyboardEvent) => {
      if (
        event.key !== "Escape" ||
        event.defaultPrevented ||
        document.querySelector('dialog:modal, [popover="auto"]:popover-open')
      ) {
        return;
      }
      if (historyOpen) {
        event.preventDefault();
        setHistoryOpen(false);
        history.current?.querySelector("summary")?.focus();
      } else if (panel && !document.querySelector('#agent-job-detail [aria-expanded="true"]')) {
        event.preventDefault();
        closePanel();
      }
    };
    document.addEventListener("click", click);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("click", click);
      document.removeEventListener("keydown", escape);
    };
  }, [active, panel, historyOpen]);

  useEffect(() => {
    if (panel === "job") document.getElementById("close-agent-job-detail")?.focus();
  }, [panel]);

  async function viewJob(job: AgentJob, source: HTMLButtonElement) {
    openPanel("job", source);
    setPosting(null);
    const request = new AbortController();
    detailRequest.current = request;
    try {
      const result = await loadPosting(job, request.signal);
      if (!request.signal.aborted) {
        setPosting(result);
        activeJobContext.set(jobContext(result));
      }
    } catch (err) {
      if (!request.signal.aborted) {
        closePanel();
        showToast(errorMessage(err, "Job details unavailable."), { variant: "error" });
      }
    }
  }

  async function removeSession(session: Session) {
    if (
      deleting ||
      !(await confirmDecision({
        title: "Delete conversation?",
        message: `“${session.title || "Untitled conversation"}” and all its messages will be permanently deleted.`,
        confirmLabel: "Delete conversation",
        destructive: true,
      }))
    ) {
      return;
    }
    setDeleting(session.id);
    try {
      await controller.remove(session.id);
      announceStatus("Conversation deleted.");
      history.current?.querySelector("summary")?.focus();
    } catch (err) {
      showToast(errorMessage(err, "Could not delete conversation."), { variant: "error" });
    } finally {
      setDeleting(null);
    }
  }

  function submit() {
    if (state.streaming) {
      controller.stop();
      return;
    }
    const text = draft.trim();
    if (!text) {
      setError("Write a message before sending.");
      input.current?.focus();
      return;
    }
    const config = requireAiConfig();
    if (!config || state.loading) return;
    setError("");
    setDraft("");
    void controller.send(text, config);
  }

  const attachLabel = state.attached.length
    ? `Attach ${state.attached.length} ${state.attached.length === 1 ? "job" : "jobs"}`
    : "Attach jobs";
  const sendLabel = state.streaming ? "Stop generating" : "Send message";
  const statusText = state.streaming
    ? state.step
      ? state.step.current != null && state.step.total != null
        ? `${state.step.label} (${state.step.current}/${state.step.total})`
        : state.step.label
      : "Generating reply…"
    : "";

  return (
    <section className="agent-workspace" aria-label="AI Assistant">
      <div id="agent-layout" className="conversation-canvas">
        <header className="conversation-tools">
          <h1 id="agent-session-title">
            {state.sessions.find((session) => session.id === state.sessionId)?.title ||
              "New conversation"}
          </h1>
          <div id="assistant-toolbar-controls">
            <div className="conversation-actions">
              <details
                ref={history}
                id="agent-history"
                className="conversation-history"
                open={historyOpen}
                onToggle={(event) => {
                  const open = event.currentTarget.open;
                  setHistoryOpen(open);
                  if (open) void controller.refreshHistory();
                }}
              >
                <summary className="glass" aria-controls="agent-session-list">
                  <Icon name="history" />
                  <span>History</span>
                </summary>
                <GlassCard className="conversation-history-menu" padding="10px" radius="20px">
                  <h2>Recent conversations</h2>
                  <div
                    id="agent-session-list"
                    className="agent-session-list"
                    aria-label="Conversations"
                  >
                    {!state.sessions.length && (
                      <p className="conversation-list-status" role="status">
                        {state.historyError
                          ? "Could not load conversations."
                          : "No previous conversations."}
                      </p>
                    )}
                    {state.sessions.map((session) => (
                      <div key={session.id} className="agent-session-chip-row">
                        <button
                          type="button"
                          className={`agent-session-chip${state.sessionId === session.id ? " active" : ""}`}
                          aria-current={state.sessionId === session.id}
                          title={session.title}
                          onClick={() => {
                            setHistoryOpen(false);
                            closePanel(false);
                            void controller.select(session.id);
                            input.current?.focus();
                          }}
                        >
                          {session.title || "Untitled conversation"}
                        </button>
                        <button
                          type="button"
                          className="agent-session-delete glass"
                          disabled={deleting === session.id}
                          aria-label={`Delete conversation: ${session.title}`}
                          title="Delete conversation"
                          onClick={() => void removeSession(session)}
                        >
                          <svg viewBox="0 0 24 24" aria-hidden="true">
                            <path d="M3.5 7h17M8.5 7V5.25c0-.69.56-1.25 1.25-1.25h4.5c.69 0 1.25.56 1.25 1.25V7M6 7l1 13h10l1-13M10 11v5M14 11v5" />
                          </svg>
                        </button>
                      </div>
                    ))}
                  </div>
                </GlassCard>
              </details>
              <GlassButton
                id="agent-new-session"
                size="sm"
                icon={<Icon name="pen" />}
                title="New conversation"
                aria-label="New conversation"
                disabled={state.loading}
                onClick={() => {
                  closePanel(false);
                  void controller.newSession().then(() => input.current?.focus());
                }}
              >
                New chat
              </GlassButton>
            </div>
          </div>
        </header>
        <div className="agent-main">
          <div
            ref={chat}
            id="agent-chat"
            className="agent-chat"
            role="log"
            aria-label="Conversation"
            aria-live="polite"
          >
            {state.loading && (
              <p className="muted-copy" role="status">
                Loading conversation…
              </p>
            )}
            {!state.loading && !state.messages.length && !state.workflows.length && (
              <Welcome
                onPrompt={(prompt) => {
                  setDraft(prompt);
                  setError("");
                  input.current?.focus();
                }}
              />
            )}
            {state.messages.map((message) => (
              <MessageView
                key={message.id}
                message={message}
                onView={(job, source) => void viewJob(job, source)}
              />
            ))}
            {state.workflows.map((workflow) => (
              <InterruptCard
                key={workflow.id}
                workflow={workflow}
                disabled={state.streaming || state.loading}
                onResume={async (wfId, intId, val) => {
                  const config = requireAiConfig();
                  if (config) await controller.resume(wfId, intId, val, config);
                }}
                onCancel={(wfId) => controller.cancelWorkflow(wfId)}
              />
            ))}
          </div>
          <div id="assistant-composer-controls" className="agent-composer-shell">
            <form
              ref={form}
              id="agent-form"
              className="agent-composer"
              autoComplete="off"
              onSubmit={(event) => {
                event.preventDefault();
                submit();
              }}
            >
              <GlassCard className="agent-composer-card" radius="26px" padding="14px">
                <div
                  data-field-control=""
                  className={`assistant-message-field${error ? " has-field-error" : ""}`}
                >
                  <textarea
                    ref={input}
                    id="agent-input"
                    className="career-input"
                    aria-label="Message the assistant"
                    aria-invalid={Boolean(error)}
                    aria-describedby={error ? "agent-input-error" : undefined}
                    rows={1}
                    maxLength={4000}
                    placeholder="Message the assistant…"
                    value={draft}
                    onChange={(event) => {
                      setDraft(event.currentTarget.value);
                      setError("");
                    }}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                        event.preventDefault();
                        submit();
                      }
                    }}
                  />
                  {error && (
                    <p id="agent-input-error" className="field-error-message">
                      {error}
                    </p>
                  )}
                </div>
                <GlassButton
                  id="agent-attach-jobs"
                  type="button"
                  variant="glass"
                  size="sm"
                  icon={<Icon name="plus" />}
                  aria-label={attachLabel}
                  title={attachLabel}
                  aria-expanded={panel === "attach"}
                  aria-controls="agent-attach-dialog"
                  onClick={(event) => openPanel("attach", event.currentTarget)}
                >
                  {attachLabel}
                </GlassButton>
                <span id="agent-reply-status" role="status">
                  {statusText}
                </span>
                <GlassButton
                  className="agent-send-button"
                  size="sm"
                  variant="filled"
                  type="submit"
                  disabled={state.loading}
                  aria-label={sendLabel}
                  title={sendLabel}
                  icon={
                    <svg className="agent-send-icon" viewBox="0 0 24 24" aria-hidden="true">
                      {state.streaming ? (
                        <rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" />
                      ) : (
                        <path d="M12 19V5m-6 6 6-6 6 6" />
                      )}
                    </svg>
                  }
                />
              </GlassCard>
            </form>
          </div>
        </div>
        {panel === "job" && (
          <aside
            id="agent-job-detail-pane"
            className="assistant-side-panel assistant-job-reader"
            aria-label="Job details"
          >
            <header className="assistant-panel-header">
              <h2>Job details</h2>
              <GlassButton
                id="close-agent-job-detail"
                type="button"
                size="sm"
                variant="clear"
                aria-label="Close job details"
                icon={<Icon name="close" />}
                onClick={() => closePanel()}
              />
            </header>
            <div id="agent-job-detail" className="job-detail-content">
              {posting ? (
                <JobDetail
                  posting={posting}
                  bookmark={<BookmarkButton kind={posting.kind} id={postingId(posting)} />}
                  onSendTo={(target) => {
                    const job = jobContext(posting);
                    closePanel(false);
                    emit("job:send-to", { target, job });
                  }}
                />
              ) : (
                <p className="loading-detail">Loading job details…</p>
              )}
            </div>
          </aside>
        )}
        <div id="assistant-dialog-controls">
          {panel === "attach" && (
            <AttachmentPanel
              attached={state.attached}
              currentJob={currentJob}
              onAttach={attach}
              onDetach={controller.detach}
              onClose={() => closePanel()}
            />
          )}
        </div>
      </div>
    </section>
  );
}
