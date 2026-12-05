import assert from "node:assert/strict";
import test from "node:test";
import { readSseEvents } from "./sse";

test("SSE parses split Unicode bytes, CRLF separators, malformed blocks and a final unterminated event", async () => {
  const bytes = new TextEncoder().encode('data: {"text":"你好"}\r\n\r\ndata: broken\n\ndata: {"done":true}');
  const response = new Response(new ReadableStream({ start(controller) { for (const byte of bytes) controller.enqueue(new Uint8Array([byte])); controller.close(); } }));
  const events = []; for await (const event of readSseEvents(response)) events.push(event);
  assert.deepEqual(events, [{ text: "你好" }, { done: true }]);
});
