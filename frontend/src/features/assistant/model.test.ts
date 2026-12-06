import assert from "node:assert/strict";
import test from "node:test";
import type { JobContext } from "../../shared/events";
import {
  attachJob,
  buildContext,
  cardEffects,
  jobsFromCards,
  restoreSession,
  type AgentCard,
} from "./model";

const job: JobContext = {
  id: "1",
  source: "public",
  title: "Engineer",
  company: "Acme",
  jd: "Role",
  workMode: "remote",
};

test("attachments deduplicate by source and id and enforce the five-job limit", () => {
  const first = attachJob([], job);
  assert.equal(attachJob(first, job), first);
  assert.equal(attachJob(first, { ...job, source: "waterloo_work" }).length, 2);
  const five = Array.from({ length: 5 }, (_, id) => ({ ...job, id: String(id) }));
  assert.throws(() => attachJob(five, { ...job, id: "six" }), /up to 5/);
});

test("attached context uses API field names and respects the description limit", () => {
  assert.equal(buildContext([]), null);
  const result = buildContext([
    { ...job, jd: "x".repeat(31000), applicationDeadline: "2026-12-20" },
  ])!;
  assert.equal(result.jobs[0].work_mode, "remote");
  assert.equal(result.jobs[0].application_deadline, "2026-12-20");
  assert.equal(result.jobs[0].jd.length, 30000);
});

test("jobsFromCards deduplicates jobs across jobs cards", () => {
  const cards: AgentCard[] = [
    { kind: "jobs", data: { items: [{ job_id: "1", title: "A" }] } },
    { kind: "jobs", data: { items: [{ job_id: "1", match_score: 90 }] } },
    { kind: "comparison", data: { jobs: [{ job_id: "2" }] } },
  ];
  assert.deepEqual(jobsFromCards(cards), [{ job_id: "1", title: "A", match_score: 90 }]);
});

test("cardEffects flags applications and profile mutations from action_result cards", () => {
  const cards: AgentCard[] = [
    { kind: "action_result", data: { action: "update_profile" } },
    { kind: "jobs", data: { items: [] } },
  ];
  assert.deepEqual(cardEffects(cards), { applications: false, profile: true });
  assert.deepEqual(
    cardEffects([{ kind: "action_result", data: { action: "remove_from_tracker" } }]),
    { applications: true, profile: false },
  );
});

test("corrupt local conversation caches are ignored", () => {
  assert.deepEqual(restoreSession("{"), { sessionId: null, sessions: [] });
  assert.deepEqual(
    restoreSession('{"sessionId":3,"sessions":[null,{}, {"id":"1","title":"Saved"}]}'),
    { sessionId: null, sessions: [{ id: "1", title: "Saved" }] },
  );
});
