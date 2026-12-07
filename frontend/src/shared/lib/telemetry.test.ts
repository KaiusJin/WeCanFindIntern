import assert from "node:assert/strict";
import test from "node:test";
import { createTelemetryQueue, type TelemetryEvent } from "./telemetry";

const baseEvent: TelemetryEvent = {
  event_type: "open",
  job_source: "public",
  job_id: "job-1",
  surface: "jobs_board",
};

test("telemetry queue ignores short dwells under 3 seconds", () => {
  const sent: TelemetryEvent[][] = [];
  const q = createTelemetryQueue({
    send: async (events) => {
      sent.push(events);
    },
    flushIntervalMs: 10000,
  });
  q.enqueue({ ...baseEvent, event_type: "dwell", dwell_ms: 2999 });
  assert.equal(q.pending(), 0);
  q.enqueue({ ...baseEvent, event_type: "dwell", dwell_ms: 3000 });
  assert.equal(q.pending(), 1);
  q.dispose();
});

test("telemetry queue flushes automatically when maxBatch is reached", async () => {
  const sent: TelemetryEvent[][] = [];
  const q = createTelemetryQueue({
    send: async (events) => {
      sent.push(events);
    },
    maxBatch: 3,
    flushIntervalMs: 10000,
  });
  q.enqueue({ ...baseEvent, job_id: "1" });
  q.enqueue({ ...baseEvent, job_id: "2" });
  assert.equal(sent.length, 0);
  q.enqueue({ ...baseEvent, job_id: "3" });
  await Promise.resolve();
  assert.equal(sent.length, 1);
  assert.equal(sent[0].length, 3);
  assert.equal(q.pending(), 0);
  q.dispose();
});

test("telemetry queue uses beacon transport on flushBeacon", () => {
  const beacons: TelemetryEvent[][] = [];
  const q = createTelemetryQueue({
    send: async () => undefined,
    beacon: (events) => {
      beacons.push(events);
      return true;
    },
    flushIntervalMs: 10000,
  });
  q.enqueue(baseEvent);
  q.flushBeacon();
  assert.equal(beacons.length, 1);
  assert.equal(beacons[0].length, 1);
  assert.equal(beacons[0][0].job_id, "job-1");
});
