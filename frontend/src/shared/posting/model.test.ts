import assert from "node:assert/strict";
import test from "node:test";
import { applyLinks, cardFields, detailFields, jobContext, type Posting } from "./model";

test("WaterlooWorks keeps board labels, zero-prefixed IDs and the submitted application's deadline", () => {
  const posting: Posting = { kind: "waterlooworks", job: {
    source_job_id: "00123", title: "Developer", organization: "R&D",
    boards: ["campus", "contract", "applications"], board_labels: { campus: "Campus jobs", contract: "Contract jobs" },
    application_deadline: "Nov 20, 2026", submitted_application_deadline: "Nov 27, 2026",
    salary: { minimum: "25", maximum: "35", interval: "hourly", currency: "CAD" },
  } };
  assert.equal(cardFields(posting).board, "Campus jobs · Contract jobs");
  assert.equal(cardFields(posting).salary, "CAD $25.00–$35.00/hour");
  assert.equal(detailFields(posting).meta, "Job ID 00123");
  assert.equal(jobContext(posting).id, "00123");
  assert.match(jobContext(posting).jd, /Nov 27/); assert.doesNotMatch(jobContext(posting).jd, /Nov 20/);
});
test("public postings retain hourly pay without inventing currency and keep recruiting terms", () => {
  const posting: Posting = { kind: "public", job: { id: "public", title: "Developer", location: { text: "Toronto, Ontario, Canada" }, recruiting_term: { display_name: "Winter 2027" }, salary: { minimum: "25.00", maximum: "35.00" } } };
  const fields = cardFields(posting);
  assert.equal(fields.salary, "$25.00–$35.00/hour"); assert.equal(fields.term, "Winter 2027");
  assert.equal(fields.location, "Toronto, Ontario, Canada");
  assert.equal(detailFields(posting).facts.some((fact) => fact.label === "Application deadline"), false);
});
test("apply actions reject executable URLs, deduplicate sources and prefer direct links", () => {
  const posting: Posting = { kind: "public", job: { id: "1", title: "Developer", sources: [
    { source: "one", url: "https://board.example/1", direct_url: "https://company.example/apply" },
    { source: "two", url: "https://company.example/apply" }, { source: "three", url: "javascript:alert(1)" },
    { source: "four", url: "file:///etc/passwd" },
  ] } };
  assert.deepEqual(applyLinks(posting).map((url) => url.href), ["https://company.example/apply"]);
});
