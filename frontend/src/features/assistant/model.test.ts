import assert from "node:assert/strict";
import test from "node:test";
import type { JobContext } from "../../shared/events";
import { attachJob, buildContext, recommendations, restoreSession, turnEffects, type ToolCall, type Turn } from "./model";

const job: JobContext = { id: "1", source: "public", title: "Engineer", company: "Acme", jd: "Role", workMode: "remote" };
test("attachments deduplicate by source and id and enforce the five-job limit", () => {
  const first = attachJob([], job);
  assert.equal(attachJob(first, job), first);
  assert.equal(attachJob(first, { ...job, source: "waterloo_work" }).length, 2);
  const five = Array.from({ length: 5 }, (_, id) => ({ ...job, id: String(id) }));
  assert.throws(() => attachJob(five, { ...job, id: "six" }), /up to 5/);
});
test("attached context uses API field names and respects the description limit", () => {
  assert.equal(buildContext([]), null);
  const result = buildContext([{ ...job, jd: "x".repeat(31000), applicationDeadline: "2026-12-20" }])!;
  assert.equal(result.jobs[0].work_mode, "remote");
  assert.equal(result.jobs[0].application_deadline, "2026-12-20");
  assert.equal(result.jobs[0].jd.length, 30000);
});
test("only successful search and recommendation tools produce deduplicated cards", () => {
  const call: ToolCall = { id: "a", tool_name: "recommend_jobs", status: "succeeded", result: { data: { recommendations: [{ job_id: "1", title: "A" }] } } };
  assert.deepEqual(recommendations([call, { ...call, id: "b", result: { data: { recommendations: [{ job_id: "1", match_score: 90 }] } } }]), [{ job_id: "1", title: "A", match_score: 90 }]);
  assert.deepEqual(recommendations([{ ...call, status: "failed" }, { ...call, tool_name: "compare_jobs" }]), []);
});
test("only successful mutations invalidate other features", () => {
  const turn = { tool_calls: [{ id: "1", status: "failed", tool_name: "add_into_tracker" }, { id: "2", status: "succeeded", tool_name: "update_profile" }] } as Turn;
  assert.deepEqual(turnEffects(turn), { applications: false, profile: true });
});
test("corrupt local conversation caches are ignored", () => {
  assert.deepEqual(restoreSession("{"), { sessionId: null, sessions: [] });
  assert.deepEqual(restoreSession('{"sessionId":3,"sessions":[null,{}, {"id":"1","title":"Saved"}]}'), { sessionId: null, sessions: [{ id: "1", title: "Saved" }] });
});
