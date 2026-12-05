import { getJson, request, sendJson } from "../../shared/lib/http";
import { readSseEvents } from "../../shared/lib/sse";
import type { JobContext } from "../../shared/events";
import type { AiConfig } from "../settings";
import { buildContext, type Approval, type Memory, type Message, type Session, type StreamEvent, type ToolCall, type Turn } from "./model";

export const listSessions = () => getJson<Session[]>("/api/v1/agent/sessions");
export const createSession = () => sendJson<{ session: Session }>("/api/v1/agent/sessions", "POST");
export const deleteSession = (id: string) => sendJson(`/api/v1/agent/sessions/${encodeURIComponent(id)}`, "DELETE");
export async function loadConversation(id: string, signal: AbortSignal) {
  const [messages, calls, approvals] = await Promise.all([
    getJson<Message[]>(`/api/v1/agent/sessions/${encodeURIComponent(id)}/messages`, { signal }),
    getJson<ToolCall[]>(`/api/v1/agent/sessions/${encodeURIComponent(id)}/tool-calls`, { signal }),
    getJson<Approval[]>(`/api/v1/agent/sessions/${encodeURIComponent(id)}/approvals`, { signal }),
  ]);
  return { messages, calls, approvals };
}
export const loadMemories = (id: string, signal?: AbortSignal) => getJson<{ memories: Memory[] }>(`/api/v1/agent/sessions/${encodeURIComponent(id)}/memory`, { signal });
export const deleteMemory = (id: string) => sendJson(`/api/v1/agent/memories/${encodeURIComponent(id)}`, "DELETE");
export const decideApproval = (id: string, approved: boolean) => sendJson<Turn>(`/api/v1/agent/approvals/${encodeURIComponent(id)}/decision`, "POST", { approved });
export async function* streamMessage(id: string, content: string, config: AiConfig, attached: JobContext[], signal: AbortSignal) {
  const response = await request(`/api/v1/agent/sessions/${encodeURIComponent(id)}/messages/stream`, {
    method: "POST", signal, timeoutMs: 300000,
    json: { ...config, content, context: buildContext(attached) },
  });
  yield* readSseEvents<StreamEvent>(response);
}
