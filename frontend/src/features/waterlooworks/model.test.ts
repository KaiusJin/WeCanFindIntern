import assert from "node:assert/strict";
import test from "node:test";
import { emptyFilters, filterCount, filterParams, isReady, statusView, transition } from "./model";

test("WaterlooWorks completion triggers each follow-up only once", () => {
  assert.equal(transition("collecting", "partial").jobsCollected, true);
  assert.equal(transition("partial", "partial").jobsCollected, false);
  assert.equal(transition("syncing_applications", "completed").applicationsSynced, true);
  assert.equal(transition("importing", "failed").collectFailed, true);
  assert.equal(transition("collecting", "failed").jobsCollected, false);
});
test("sync controls require an open ready browser and disable during work", () => {
  assert.equal(isReady({ status: "completed", browser_open: false }), false);
  assert.equal(isReady({ status: "partial", browser_open: true }), true);
  assert.equal(statusView({ status: "syncing_applications" }).launchDisabled, true);
});
test("WaterlooWorks filters preserve multiple board sources and exclude search terms from badge counts", () => {
  const filters = { ...emptyFilters(), query: "  Developer  ", boards: ["campus", "applications"], workModes: ["remote"], city: " Waterloo " };
  const params = filterParams(filters);
  assert.equal(params.get("query"), "Developer");
  assert.deepEqual(params.getAll("board"), ["campus", "applications"]);
  assert.equal(params.get("city"), "Waterloo"); assert.equal(filterCount(filters), 4);
});
