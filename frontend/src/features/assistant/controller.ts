import type { JobContext } from "../../shared/events";
import { errorMessage } from "../../shared/lib/http";
import { createStore } from "../../shared/lib/store";
import type { AiConfig } from "../settings";
import * as api from "./api";
import {
  attachJob,
  restoreSession,
  SESSION_STORAGE_KEY,
  type AgentCard,
  type AgentWorkflow,
  type ChatMessage,
  type Session,
  type TurnStepStatus,
} from "./model";

type State = {
  sessionId: string | null;
  sessions: Session[];
  messages: ChatMessage[];
  workflows: AgentWorkflow[];
  attached: JobContext[];
  streaming: boolean;
  activeTurnId: string | null;
  step: TurnStepStatus | null;
  loading: boolean;
  historyError: boolean;
  revision: number;
};

type Options = {
  api?: typeof api;
  storage?: Pick<Storage, "getItem" | "setItem">;
  error: (message: string) => void;
  effects: (cards: AgentCard[]) => void;
};

const MAX_RECONNECTS = 2;

/** Owns a conversation's async lifetime. A superseded request never changes the new conversation. */
export function createAssistantController(options: Options) {
  const backend = options.api || api;
  let saved = { sessionId: null as string | null, sessions: [] as Session[] };
  try {
    saved = restoreSession(options.storage?.getItem(SESSION_STORAGE_KEY) || null);
  } catch {
    /* Storage may be disabled. */
  }
  const store = createStore<State>({
    ...saved,
    messages: [],
    workflows: [],
    attached: [],
    streaming: false,
    activeTurnId: null,
    step: null,
    loading: false,
    historyError: false,
    revision: 0,
  });
  const patch = (value: Partial<State>) => store.set((current) => ({ ...current, ...value }));
  let operation = 0;
  let historyRequest = 0;
  let active: AbortController | null = null;
  let started = false;
  let sequence = 0;

  const persist = () => {
    const { sessionId, sessions } = store.get();
    try {
      options.storage?.setItem(SESSION_STORAGE_KEY, JSON.stringify({ sessionId, sessions }));
    } catch {
      /* Optional cache. */
    }
  };

  const cancelLocal = () => {
    operation++;
    active?.abort();
    active = null;
    patch({ streaming: false, activeTurnId: null, step: null, loading: false });
  };

  async function refreshHistory() {
    const request = ++historyRequest;
    try {
      const sessions = await backend.listSessions();
      if (request !== historyRequest) return;
      patch({ sessions, historyError: false });
      persist();
    } catch {
      if (request === historyRequest) patch({ historyError: true });
    }
  }

  async function consumeTurn(
    turnId: string,
    replyId: string,
    version: number,
    controller: AbortController,
  ) {
    patch({ activeTurnId: turnId });
    const updateReply = (update: (message: ChatMessage) => ChatMessage) =>
      store.set((current) => ({
        ...current,
        messages: current.messages.map((message) => (message.id === replyId ? update(message) : message)),
      }));

    const collectedCards: AgentCard[] = [];
    let lastSeq = 0;
    let finished = false;
    let streamError: string | null = null;

    for (let attempt = 0; attempt <= MAX_RECONNECTS; attempt++) {
      if (version !== operation || controller.signal.aborted || finished) break;
      try {
        for await (const event of backend.streamTurnEvents(turnId, lastSeq, controller.signal)) {
          if (version !== operation || controller.signal.aborted) break;
          if (typeof event.seq === "number" && event.seq > lastSeq) lastSeq = event.seq;

          if (event.type === "text_delta") {
            updateReply((reply) => ({
              ...reply,
              thinking: false,
              content: reply.content + event.delta,
            }));
          } else if (event.type === "step") {
            patch({
              step: event.status === "started" ? { label: event.label } : null,
            });
          } else if (event.type === "progress") {
            patch({
              step: { label: event.message, current: event.current, total: event.total },
            });
          } else if (event.type === "card") {
            collectedCards.push(event.card);
            updateReply((reply) => ({
              ...reply,
              thinking: false,
              cards: [...reply.cards, event.card],
            }));
          } else if (event.type === "interrupt") {
            const workflow: AgentWorkflow = {
              id: event.workflow_id,
              session_id: store.get().sessionId || "",
              name: event.workflow,
              title: event.title || event.workflow,
              status: "waiting",
              waiting: {
                interrupt_id: event.interrupt_id,
                kind: event.kind,
                payload: event.payload,
              },
            };
            patch({
              workflows: [
                ...store.get().workflows.filter((item) => item.id !== workflow.id),
                workflow,
              ],
            });
          } else if (event.type === "workflow") {
            if (["completed", "failed", "cancelled"].includes(event.status)) {
              patch({
                workflows: store.get().workflows.filter((item) => item.id !== event.workflow_id),
              });
            }
          } else if (event.type === "error") {
            streamError = event.detail || "Agent request failed.";
          } else if (event.type === "turn.finished") {
            finished = true;
          }
        }
        if (finished || controller.signal.aborted || version !== operation) break;
      } catch (error) {
        if (controller.signal.aborted || version !== operation) break;
        if (attempt === MAX_RECONNECTS) throw error;
      }
    }

    if (version !== operation) return;
    if (collectedCards.length > 0) options.effects(collectedCards);
    if (streamError && !controller.signal.aborted) {
      throw new Error(streamError);
    }
    if (!finished && !controller.signal.aborted) {
      throw new Error("The Agent response ended before finishing.");
    }
    // Remove empty placeholder reply if the turn produced no text or cards (e.g. pure interrupt).
    store.set((current) => ({
      ...current,
      messages: current.messages.filter(
        (m) => m.id !== replyId || m.content.trim().length > 0 || m.cards.length > 0 || m.stopped,
      ),
      revision: current.revision + 1,
    }));
    void refreshHistory();
  }

  async function select(id: string | null, preserveAttachments = false) {
    cancelLocal();
    const version = operation;
    const controller = new AbortController();
    active = controller;
    patch({
      sessionId: id,
      messages: [],
      workflows: [],
      loading: Boolean(id),
      attached: preserveAttachments ? store.get().attached : [],
      revision: store.get().revision + 1,
    });
    persist();
    if (!id) return;
    try {
      const result = await backend.loadConversation(id, controller.signal);
      if (version !== operation) return;
      const messages: ChatMessage[] = result.messages.map((message) => ({
        ...message,
        cards: Array.isArray(message.cards) ? message.cards : [],
      }));
      const waiting = result.workflows.filter((wf) => wf.status === "waiting" && wf.waiting);
      patch({ messages, workflows: waiting, loading: false });
      if (result.runningTurn && result.runningTurn.status === "running") {
        const replyId = `reply-${++sequence}`;
        store.set((current) => ({
          ...current,
          streaming: true,
          messages: [
            ...current.messages,
            { id: replyId, role: "assistant", content: "", cards: [], thinking: true },
          ],
        }));
        try {
          await consumeTurn(result.runningTurn.id, replyId, version, controller);
        } catch (error) {
          if (version === operation && !controller.signal.aborted) {
            options.error(errorMessage(error, "Agent response failed."));
          }
        } finally {
          if (version === operation) {
            patch({ streaming: false, activeTurnId: null, step: null });
          }
        }
      }
    } catch (error) {
      if (version === operation) {
        options.error(errorMessage(error, "Conversation could not be loaded."));
      }
    } finally {
      if (version === operation) {
        patch({ loading: false });
        active = null;
      }
    }
  }

  async function newSession() {
    cancelLocal();
    const version = operation;
    patch({ loading: true });
    try {
      const { session } = await backend.createSession();
      if (version !== operation) return;
      await select(session.id);
      await refreshHistory();
    } catch (error) {
      if (version === operation) options.error(errorMessage(error));
    } finally {
      if (version === operation) patch({ loading: false });
    }
  }

  async function send(text: string, config: AiConfig) {
    if (store.get().streaming || store.get().loading) return;
    const version = ++operation;
    const controller = new AbortController();
    active = controller;
    const replyId = `reply-${++sequence}`;
    const attached = store.get().attached;
    store.set((current) => ({
      ...current,
      streaming: true,
      step: null,
      messages: [
        ...current.messages,
        { id: `user-${sequence}`, role: "user", content: text, cards: [] },
        { id: replyId, role: "assistant", content: "", cards: [], thinking: true },
      ],
    }));
    const updateReply = (update: (message: ChatMessage) => ChatMessage) =>
      store.set((current) => ({
        ...current,
        messages: current.messages.map((message) => (message.id === replyId ? update(message) : message)),
      }));
    try {
      let sessionId = store.get().sessionId;
      if (!sessionId) {
        const { session } = await backend.createSession();
        if (version !== operation || controller.signal.aborted) return;
        sessionId = session.id;
        patch({ sessionId });
        persist();
      }
      const startedTurn = await backend.sendMessage(
        sessionId,
        text,
        config,
        attached,
        controller.signal,
      );
      if (version !== operation || controller.signal.aborted) return;
      await consumeTurn(startedTurn.turn_id, replyId, version, controller);
    } catch (error) {
      if (version === operation && !controller.signal.aborted) {
        options.error(errorMessage(error, "Agent response failed."));
      }
    } finally {
      if (version === operation) {
        updateReply((reply) => ({
          ...reply,
          thinking: false,
          stopped: controller.signal.aborted,
        }));
        patch({ streaming: false, activeTurnId: null, step: null });
        active = null;
      }
    }
  }

  async function resume(
    workflowId: string,
    interruptId: string,
    value: Record<string, unknown>,
    config?: AiConfig | null,
  ) {
    if (store.get().streaming || store.get().loading) return;
    const version = ++operation;
    const controller = new AbortController();
    active = controller;
    const replyId = `reply-${++sequence}`;
    store.set((current) => ({
      ...current,
      streaming: true,
      step: null,
      workflows: current.workflows.filter((wf) => wf.id !== workflowId),
      messages: [
        ...current.messages,
        { id: replyId, role: "assistant", content: "", cards: [], thinking: true },
      ],
    }));
    try {
      const startedTurn = await backend.resumeWorkflow(
        workflowId,
        interruptId,
        value,
        config,
        controller.signal,
      );
      if (version !== operation || controller.signal.aborted) return;
      await consumeTurn(startedTurn.turn_id, replyId, version, controller);
    } catch (error) {
      if (version === operation && !controller.signal.aborted) {
        options.error(errorMessage(error, "Could not resume workflow."));
      }
    } finally {
      if (version === operation) {
        store.set((current) => ({
          ...current,
          messages: current.messages.map((m) =>
            m.id === replyId ? { ...m, thinking: false, stopped: controller.signal.aborted } : m,
          ),
        }));
        patch({ streaming: false, activeTurnId: null, step: null });
        active = null;
      }
    }
  }

  async function cancelWorkflow(workflowId: string) {
    await backend.cancelWorkflow(workflowId);
    patch({ workflows: store.get().workflows.filter((wf) => wf.id !== workflowId) });
  }

  return {
    store,
    refreshHistory,
    select,
    newSession,
    send,
    resume,
    cancelWorkflow,
    start() {
      if (!started) {
        started = true;
        void refreshHistory();
        void select(store.get().sessionId, true);
      }
    },
    stop() {
      const turnId = store.get().activeTurnId;
      active?.abort();
      if (turnId) void backend.cancelTurn(turnId).catch(() => {});
    },
    dispose: cancelLocal,
    attach(job: JobContext) {
      patch({ attached: attachJob(store.get().attached, job) });
    },
    detach(key: string) {
      patch({ attached: store.get().attached.filter((job) => `${job.source}:${job.id}` !== key) });
    },
    async remove(id: string) {
      await backend.deleteSession(id);
      patch({ sessions: store.get().sessions.filter((session) => session.id !== id) });
      if (store.get().sessionId === id) await select(store.get().sessions[0]?.id || null);
      persist();
      await refreshHistory();
    },
  };
}
