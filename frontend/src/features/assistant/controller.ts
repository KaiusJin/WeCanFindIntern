import type { JobContext } from "../../shared/events";
import { createStore } from "../../shared/lib/store";
import { errorMessage } from "../../shared/lib/http";
import type { AiConfig } from "../settings";
import * as api from "./api";
import { attachJob, restoreSession, SESSION_STORAGE_KEY, type Approval, type ChatMessage, type Session, type Turn } from "./model";

type State = {
  sessionId: string | null; sessions: Session[]; messages: ChatMessage[]; approvals: Approval[];
  attached: JobContext[]; streaming: boolean; loading: boolean; historyError: boolean; revision: number;
};
type Options = { api?: typeof api; storage?: Pick<Storage, "getItem" | "setItem">; error: (message: string) => void; effects: (turn: Turn) => void };

/** Owns a conversation's async lifetime. A superseded request never changes the new conversation. */
export function createAssistantController(options: Options) {
  const backend = options.api || api;
  let saved = { sessionId: null as string | null, sessions: [] as Session[] };
  try { saved = restoreSession(options.storage?.getItem(SESSION_STORAGE_KEY) || null); } catch { /* Storage may be disabled. */ }
  const store = createStore<State>({ ...saved, messages: [], approvals: [], attached: [], streaming: false, loading: false, historyError: false, revision: 0 });
  const patch = (value: Partial<State>) => store.set((current) => ({ ...current, ...value }));
  let operation = 0;
  let historyRequest = 0;
  let active: AbortController | null = null;
  let started = false;
  let sequence = 0;
  const persist = () => {
    const { sessionId, sessions } = store.get();
    try { options.storage?.setItem(SESSION_STORAGE_KEY, JSON.stringify({ sessionId, sessions })); } catch { /* Optional cache. */ }
  };
  const cancel = () => { operation++; active?.abort(); active = null; patch({ streaming: false, loading: false }); };
  async function refreshHistory() {
    const request = ++historyRequest;
    try {
      const sessions = await backend.listSessions();
      if (request !== historyRequest) return;
      patch({ sessions, historyError: false });
      persist();
    } catch { if (request === historyRequest) patch({ historyError: true }); }
  }
  async function select(id: string | null, preserveAttachments = false) {
    cancel();
    const version = operation;
    const controller = new AbortController();
    active = controller;
    patch({ sessionId: id, messages: [], approvals: [], loading: Boolean(id), attached: preserveAttachments ? store.get().attached : [], revision: store.get().revision + 1 });
    persist();
    if (!id) return;
    try {
      const result = await backend.loadConversation(id, controller.signal);
      if (version !== operation) return;
      patch({ messages: result.messages.map((message) => ({ ...message, calls: result.calls.filter((call) => call.message_id === message.id) })), approvals: result.approvals });
    } catch (error) {
      if (version === operation) options.error(errorMessage(error, "Conversation could not be loaded."));
    } finally { if (version === operation) { patch({ loading: false }); active = null; } }
  }
  async function newSession() {
    cancel();
    const version = operation;
    patch({ loading: true });
    try {
      const { session } = await backend.createSession();
      if (version !== operation) return;
      await select(session.id);
      await refreshHistory();
    } catch (error) { if (version === operation) options.error(errorMessage(error)); }
    finally { if (version === operation) patch({ loading: false }); }
  }
  function finalize(result: Turn, messageId?: string) {
    store.set((current) => {
      const message: ChatMessage = { ...result.message, calls: result.tool_calls };
      const existing = messageId ? current.messages.findIndex((item) => item.id === messageId) : -1;
      const messages = [...current.messages];
      if (existing >= 0) messages[existing] = message; else messages.push(message);
      let approvals = current.approvals.filter((approval) => approval.id !== result.approval?.id);
      if (result.pending_approval && !approvals.some((item) => item.id === result.pending_approval!.id)) approvals = [...approvals, result.pending_approval];
      return { ...current, sessionId: result.session.id, messages, approvals, revision: current.revision + 1 };
    });
    persist();
    options.effects(result);
  }
  async function send(text: string, config: AiConfig) {
    if (store.get().streaming || store.get().loading) return;
    const version = ++operation;
    const controller = new AbortController();
    active = controller;
    const id = `reply-${++sequence}`;
    const attached = store.get().attached;
    store.set((current) => ({ ...current, streaming: true, messages: [...current.messages,
      { id: `user-${sequence}`, role: "user", content: text, calls: [] },
      { id, role: "assistant", content: "", calls: [], thinking: true },
    ] }));
    const updateReply = (update: (message: ChatMessage) => ChatMessage) => store.set((current) => ({ ...current, messages: current.messages.map((message) => message.id === id ? update(message) : message) }));
    let done = false;
    try {
      let sessionId = store.get().sessionId;
      if (!sessionId) {
        const { session } = await backend.createSession();
        if (version !== operation || controller.signal.aborted) return;
        sessionId = session.id;
        patch({ sessionId });
        persist();
      }
      for await (const event of backend.streamMessage(sessionId, text, config, attached, controller.signal)) {
        if (version !== operation || controller.signal.aborted) break;
        if (event.type === "text_delta") updateReply((reply) => ({ ...reply, thinking: false, content: reply.content + event.delta }));
        else if (event.type === "tool") updateReply((reply) => ({ ...reply, thinking: false, calls: [...reply.calls.filter((call) => call.id !== event.tool_call.id), event.tool_call] }));
        else if (event.type === "approval") patch({ approvals: [...store.get().approvals.filter((item) => item.id !== event.approval.id), event.approval] });
        else if (event.type === "error") throw new Error(event.detail || "Agent request failed");
        else if (event.type === "done") { done = true; finalize(event.result, id); void refreshHistory(); }
      }
      if (version === operation && !done && !controller.signal.aborted) throw new Error("The Agent response ended before a final result was received.");
    } catch (error) { if (version === operation && !controller.signal.aborted) options.error(errorMessage(error, "Agent response failed.")); }
    finally {
      if (version === operation) {
        updateReply((reply) => ({ ...reply, thinking: false, stopped: controller.signal.aborted }));
        patch({ streaming: false });
        active = null;
      }
    }
  }
  return {
    store, refreshHistory, select, newSession, send,
    start() { if (!started) { started = true; void refreshHistory(); void select(store.get().sessionId, true); } },
    stop() { active?.abort(); },
    dispose: cancel,
    attach(job: JobContext) { patch({ attached: attachJob(store.get().attached, job) }); },
    detach(key: string) { patch({ attached: store.get().attached.filter((job) => `${job.source}:${job.id}` !== key) }); },
    async remove(id: string) {
      await backend.deleteSession(id);
      patch({ sessions: store.get().sessions.filter((session) => session.id !== id) });
      if (store.get().sessionId === id) await select(store.get().sessions[0]?.id || null);
      persist();
      await refreshHistory();
    },
    async decide(id: string, approved: boolean) {
      const version = operation;
      const result = await backend.decideApproval(id, approved);
      if (version === operation) finalize(result);
      else options.effects(result);
    },
  };
}
export type AssistantController = ReturnType<typeof createAssistantController>;
