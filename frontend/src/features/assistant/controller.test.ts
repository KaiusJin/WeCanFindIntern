import assert from "node:assert/strict";
import test from "node:test";
import * as api from "./api";
import { createAssistantController } from "./controller";
import type { AgentCard, TurnEvent } from "./model";

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((r) => {
    resolve = r;
  });
  return { promise, resolve };
}

const config = { provider: "Ollama", model_name: "fake", api_key: null };

function setup(overrides: Partial<typeof api> = {}) {
  const errors: string[] = [];
  const effects: AgentCard[][] = [];
  const backend: typeof api = {
    ...api,
    listSessions: async () => [
      { id: "s1", title: "First" },
      { id: "s2", title: "Second" },
    ],
    createSession: async () => ({ session: { id: "s1", title: "First" } }),
    loadConversation: async () => ({ messages: [], workflows: [], runningTurn: null }),
    deleteSession: async () => undefined,
    sendMessage: async (sessionId) => ({ turn_id: "t1", session_id: sessionId }),
    resumeWorkflow: async (wfId) => ({ turn_id: "t2", session_id: "s1", workflow_id: wfId }),
    cancelWorkflow: async (wfId) => ({
      id: wfId,
      session_id: "s1",
      name: "confirm_action",
      title: "Confirm",
      status: "cancelled",
    }),
    cancelTurn: async () => ({ cancelled: true }),
    ...overrides,
  };
  const controller = createAssistantController({
    api: backend,
    error: (error) => errors.push(error),
    effects: (cards) => effects.push(cards),
  });
  return { controller, errors, effects };
}

test("an old conversation response cannot overwrite a newer selection", async () => {
  const old = deferred<Awaited<ReturnType<typeof api.loadConversation>>>();
  const { controller } = setup({
    loadConversation: async (id) =>
      id === "s1"
        ? old.promise
        : {
            messages: [{ id: "new", role: "user", content: "Second", cards: [] }],
            workflows: [],
            runningTurn: null,
          },
  });
  const first = controller.select("s1");
  await controller.select("s2");
  old.resolve({
    messages: [{ id: "old", role: "user", content: "First", cards: [] }],
    workflows: [],
    runningTurn: null,
  });
  await first;
  assert.equal(controller.store.get().sessionId, "s2");
  assert.equal(controller.store.get().messages[0].content, "Second");
});

test("turn stream collects text, cards, interrupts and emits effects", async () => {
  const { controller, errors, effects } = setup({
    streamTurnEvents: async function* (): AsyncGenerator<TurnEvent> {
      yield { seq: 1, type: "turn.started", turn_id: "t1" };
      yield { seq: 2, type: "text_delta", delta: "Hello " };
      yield { seq: 3, type: "text_delta", delta: "world" };
      yield {
        seq: 4,
        type: "card",
        card: { kind: "action_result", data: { action: "add_into_tracker" } },
      };
      yield {
        seq: 5,
        type: "interrupt",
        workflow_id: "wf1",
        workflow: "confirm_action",
        title: "Confirm",
        interrupt_id: "int1",
        kind: "approval",
        payload: { title: "Confirm", items: [] },
      };
      yield { seq: 6, type: "done" };
      yield { seq: 7, type: "turn.finished", status: "completed" };
    },
  });
  await controller.send("Hello", config);
  assert.equal(controller.store.get().messages.length, 2);
  assert.equal(controller.store.get().messages[1].content, "Hello world");
  assert.equal(controller.store.get().messages[1].cards.length, 1);
  assert.equal(controller.store.get().workflows.length, 1);
  assert.equal(controller.store.get().streaming, false);
  assert.equal(effects.length, 1);
  assert.deepEqual(errors, []);
});

test("turn stream reconnects with after=lastSeq on transient disconnect", async () => {
  const seenAfter: number[] = [];
  const { controller, errors } = setup({
    streamTurnEvents: async function* (_turnId, after): AsyncGenerator<TurnEvent> {
      seenAfter.push(after);
      if (after === 0) {
        yield { seq: 1, type: "text_delta", delta: "Part 1 " };
        throw new Error("Network drop");
      }
      yield { seq: 2, type: "text_delta", delta: "Part 2" };
      yield { seq: 3, type: "turn.finished", status: "completed" };
    },
  });
  await controller.send("Hi", config);
  assert.deepEqual(seenAfter, [0, 1]);
  assert.equal(controller.store.get().messages[1].content, "Part 1 Part 2");
  assert.deepEqual(errors, []);
});

test("switching sessions during a stream discards late events", async () => {
  const next = deferred<void>();
  const started = deferred<void>();
  const { controller, effects } = setup({
    streamTurnEvents: async function* (): AsyncGenerator<TurnEvent> {
      yield { seq: 1, type: "text_delta", delta: "Old" };
      started.resolve();
      await next.promise;
      yield { seq: 2, type: "turn.finished", status: "completed" };
    },
  });
  const sending = controller.send("Hello", config);
  await started.promise;
  await controller.select("s2");
  next.resolve();
  await sending;
  assert.equal(controller.store.get().sessionId, "s2");
  assert.deepEqual(controller.store.get().messages, []);
  assert.equal(effects.length, 0);
});

test("Stop keeps the partial reply and does not show an error", async () => {
  let cancelledTurnId = "";
  const { controller, errors } = setup({
    cancelTurn: async (id) => {
      cancelledTurnId = id;
      return { cancelled: true };
    },
    streamTurnEvents: async function* (_id, _after, signal): AsyncGenerator<TurnEvent> {
      yield { seq: 1, type: "text_delta", delta: "Partial" };
      controller.stop();
      assert.equal(signal.aborted, true);
      throw new DOMException("Aborted", "AbortError");
    },
  });
  await controller.send("Hello", config);
  assert.equal(cancelledTurnId, "t1");
  assert.equal(controller.store.get().messages[1].content, "Partial");
  assert.equal(controller.store.get().messages[1].stopped, true);
  assert.deepEqual(errors, []);
});

test("a stream without turn.finished reports failure and releases the composer", async () => {
  const { controller, errors } = setup({
    streamTurnEvents: async function* (): AsyncGenerator<TurnEvent> {
      yield { seq: 1, type: "text_delta", delta: "Truncated" };
    },
  });
  await controller.send("Hello", config);
  assert.match(errors[0], /before finishing/);
  assert.equal(controller.store.get().streaming, false);
});

test("deleting the current conversation selects the next persisted conversation", async () => {
  const { controller } = setup();
  await controller.refreshHistory();
  await controller.select("s1");
  await controller.remove("s1");
  assert.equal(controller.store.get().sessionId, "s2");
});
