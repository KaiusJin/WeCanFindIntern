import type { JobContext } from "../../shared/events";
import { getJson, request, sendJson } from "../../shared/lib/http";
import { readSseEvents } from "../../shared/lib/sse";
import type { AiConfig } from "../settings";
import {
  buildContext,
  type AgentTurn,
  type AgentWorkflow,
  type Message,
  type Session,
  type TurnEvent,
  type TurnStarted,
} from "./model";

export const listSessions = () => getJson<Session[]>("/api/v1/agent/sessions");
export const createSession = () => sendJson<{ session: Session }>("/api/v1/agent/sessions", "POST");
export const deleteSession = (id: string) =>
  sendJson(`/api/v1/agent/sessions/${encodeURIComponent(id)}`, "DELETE");

export async function loadConversation(id: string, signal: AbortSignal) {
  const encoded = encodeURIComponent(id);
  const [messages, workflows, runningTurn] = await Promise.all([
    getJson<Message[]>(`/api/v1/agent/sessions/${encoded}/messages`, { signal }),
    getJson<AgentWorkflow[]>(`/api/v1/agent/sessions/${encoded}/workflows?active=true`, { signal }),
    getJson<AgentTurn | null>(`/api/v1/agent/sessions/${encoded}/turn`, { signal }),
  ]);
  return { messages, workflows, runningTurn };
}

export const sendMessage = (
  sessionId: string,
  content: string,
  config: AiConfig,
  attached: JobContext[],
  signal?: AbortSignal,
) =>
  sendJson<TurnStarted>(
    `/api/v1/agent/sessions/${encodeURIComponent(sessionId)}/messages`,
    "POST",
    { ...config, content, context: buildContext(attached) },
    { signal },
  );

export const resumeWorkflow = (
  workflowId: string,
  interruptId: string,
  value: Record<string, unknown>,
  config?: AiConfig | null,
  signal?: AbortSignal,
) =>
  sendJson<TurnStarted>(
    `/api/v1/agent/workflows/${encodeURIComponent(workflowId)}/resume`,
    "POST",
    { ...(config || {}), interrupt_id: interruptId, value },
    { signal },
  );

export const cancelWorkflow = (workflowId: string) =>
  sendJson<AgentWorkflow>(
    `/api/v1/agent/workflows/${encodeURIComponent(workflowId)}/cancel`,
    "POST",
  );

export const cancelTurn = (turnId: string) =>
  sendJson<{ cancelled: boolean }>(
    `/api/v1/agent/turns/${encodeURIComponent(turnId)}/cancel`,
    "POST",
  );

export async function* streamTurnEvents(
  turnId: string,
  after: number,
  signal: AbortSignal,
): AsyncGenerator<TurnEvent> {
  const response = await request(
    `/api/v1/agent/turns/${encodeURIComponent(turnId)}/events?after=${after}`,
    { method: "GET", signal, timeoutMs: 300000 },
  );
  yield* readSseEvents<TurnEvent>(response);
}
