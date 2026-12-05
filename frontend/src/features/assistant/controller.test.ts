import assert from "node:assert/strict";
import test from "node:test";
import * as api from "./api";
import { createAssistantController } from "./controller";
import type { StreamEvent, Turn } from "./model";

function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>((r) => { resolve = r; }); return { promise, resolve }; }
const config = { provider: "Ollama", model_name: "fake", api_key: null };
const turn: Turn = { session: { id: "s1", title: "First" }, message: { id: "m1", role: "assistant", content: "Final reply" }, tool_calls: [] };
function setup(overrides: Partial<typeof api> = {}) {
  const errors: string[] = [];
  const effects: Turn[] = [];
  const backend: typeof api = { ...api,
    listSessions: async () => [{ id: "s1", title: "First" }, { id: "s2", title: "Second" }],
    createSession: async () => ({ session: { id: "s1", title: "First" } }),
    loadConversation: async () => ({ messages: [], calls: [], approvals: [] }),
    deleteSession: async () => undefined,
    ...overrides,
  };
  const controller = createAssistantController({ api: backend, error: (error) => errors.push(error), effects: (turn) => effects.push(turn) });
  return { controller, errors, effects };
}
test("an old conversation response cannot overwrite a newer selection", async () => {
  const old = deferred<Awaited<ReturnType<typeof api.loadConversation>>>();
  const { controller } = setup({ loadConversation: async (id) => id === "s1" ? old.promise : { messages: [{ id: "new", role: "user", content: "Second" }], calls: [], approvals: [] } });
  const first = controller.select("s1");
  await controller.select("s2");
  old.resolve({ messages: [{ id: "old", role: "user", content: "First" }], calls: [], approvals: [] });
  await first;
  assert.equal(controller.store.get().sessionId, "s2");
  assert.equal(controller.store.get().messages[0].content, "Second");
});
test("stream deltas finalize once, preserve approvals, and apply effects", async () => {
  const approval = { id: "a", tool_name: "update_profile", preview: {} };
  const { controller, errors, effects } = setup({ streamMessage: async function* () {
    yield { type: "text_delta", delta: "Partial" };
    yield { type: "approval", approval };
    yield { type: "done", result: { ...turn, pending_approval: approval } };
  } });
  await controller.send("Hello", config);
  assert.equal(controller.store.get().messages.length, 2);
  assert.equal(controller.store.get().messages[1].content, "Final reply");
  assert.equal(controller.store.get().approvals.length, 1);
  assert.equal(controller.store.get().streaming, false);
  assert.equal(effects.length, 1); assert.deepEqual(errors, []);
});
test("switching sessions during a stream discards late events and finalization", async () => {
  const next = deferred<void>();
  const started = deferred<void>();
  const { controller, effects } = setup({ streamMessage: async function* () {
    yield { type: "text_delta", delta: "Old" }; started.resolve(); await next.promise;
    yield { type: "done", result: turn };
  } });
  const sending = controller.send("Hello", config);
  await started.promise; await controller.select("s2"); next.resolve(); await sending;
  assert.equal(controller.store.get().sessionId, "s2");
  assert.deepEqual(controller.store.get().messages, []); assert.equal(effects.length, 0);
});
test("Stop keeps the partial reply and does not show an error", async () => {
  const { controller, errors } = setup({ streamMessage: async function* (_id, _text, _config, _attached, signal): AsyncGenerator<StreamEvent> {
    yield { type: "text_delta", delta: "Partial" };
    controller.stop();
    assert.equal(signal.aborted, true);
    throw new DOMException("Aborted", "AbortError");
  } });
  await controller.send("Hello", config);
  assert.equal(controller.store.get().messages[1].content, "Partial");
  assert.equal(controller.store.get().messages[1].stopped, true); assert.deepEqual(errors, []);
});
test("a stream without a final result reports failure and releases the composer", async () => {
  const { controller, errors } = setup({ streamMessage: async function* () { yield { type: "text_delta", delta: "Truncated" }; } });
  await controller.send("Hello", config);
  assert.match(errors[0], /before a final result/); assert.equal(controller.store.get().streaming, false);
});
test("deleting the current conversation selects the next persisted conversation", async () => {
  const { controller } = setup(); await controller.refreshHistory(); await controller.select("s1");
  await controller.remove("s1");
  assert.equal(controller.store.get().sessionId, "s2");
});
