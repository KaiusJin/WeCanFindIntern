import assert from "node:assert/strict";
import test from "node:test";
import { emptyFilters, filterParams, jobSyncStatusView, payErrors, withSelected } from "./model";

test("public filters repeat selected facets and preserve a zero salary bound", () => {
  const filters = emptyFilters(); filters.facets.country = ["CA", "US"]; filters.hourlyMin = "0"; filters.query = "  backend  ";
  const params = filterParams(filters);
  assert.deepEqual(params.getAll("country"), ["CA", "US"]); assert.equal(params.get("hourly_salary_min"), "0"); assert.equal(params.get("query"), "backend");
});
test("pay filters reject negative, nonfinite and reversed ranges without rejecting empty bounds", () => {
  assert.deepEqual(payErrors("", ""), {}); assert.deepEqual(payErrors("0", "25"), {});
  assert.ok(payErrors("-1", "25").min); assert.ok(payErrors("NaN", "Infinity").min); assert.ok(payErrors("30", "20").max);
});
test("regions selected from the map stay available even when absent from current facets", () => {
  assert.deepEqual(withSelected([{ value: "ON,CA", count: 1 }], ["QC,CA"]), [{ value: "ON,CA", count: 1 }, { value: "QC,CA", count: 0 }]);
});
test("desktop sync reports the installed feed version and ongoing runs", () => {
  assert.equal(jobSyncStatusView(null).hidden, true);
  assert.equal(jobSyncStatusView({ enabled: true, running: true }).state, "running");
  const view = jobSyncStatusView({ enabled: true, running: false, last_result: { status: "success", version: 7 } });
  assert.equal(view.state, "success"); assert.match(view.text, /v7/);
});
