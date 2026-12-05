import assert from "node:assert/strict";
import test from "node:test";
import { renderJobCard, renderJobDetail } from "../modules/helpers.js";

const salary = { minimum: "25", maximum: "35", interval: "hourly", currency: "CAD" };

test("WaterlooWorks rows and details show every source board, the current deadline, ID and pay", () => {
  const job = {
    source_job_id: "00123", title: "Developer", organization: "R&D",
    boards: ["campus", "contract"], board_labels: { campus: "Campus jobs", contract: "Contract jobs" },
    application_deadline: "Nov 20, 2026 9:00 AM", submitted_application_deadline: "Nov 27, 2026 9:00 AM",
    application_term: "Winter 2027", salary,
  };
  for (const render of [renderJobCard, renderJobDetail]) {
    const html = render(job, { waterlooWorks: true });
    for (const value of ["Job ID 00123", "Campus jobs", "Contract jobs", "Nov 27, 2026 9:00 AM", "CAD $25.00–$35.00/hour"]) {
      assert.ok(html.includes(value), value);
    }
    assert.doesNotMatch(html, /Winter 2027|Recruiting term|Nov 20|Posted Job ID/);
    const noBoard = render({ ...job, boards: [], submitted_application_deadline: null, salary: null }, { waterlooWorks: true });
    assert.match(noBoard, /Nov 20, 2026 9:00 AM/);
    assert.match(noBoard, /Salary not disclosed/);
    assert.doesNotMatch(noBoard, /All boards|Campus jobs|Contract jobs/);
  }
});

test("public rows and details show the feed's location text, recruiting term and hourly pay", () => {
  // Public feed salaries are hourly with no interval or currency.
  const job = {
    id: "public-123", title: "Developer", company_name: "R&D", recruiting_term: { display_name: "Winter 2027" },
    location: { text: "Toronto, Ontario, Canada", city: "Toronto", region_code: "ON", country_code: "CA" },
    date_posted: "2026-11-21", sources: [{ url: "https://example.com/apply" }],
    salary: { minimum: "25.00", maximum: "35.00" },
  };
  for (const render of [renderJobCard, renderJobDetail]) {
    const html = render(job);
    assert.match(html, /Winter 2027/);
    assert.match(html, /Toronto, Ontario, Canada/);
    assert.ok(html.includes("$25.00–$35.00/hour"));
    assert.doesNotMatch(html, /CAD|USD|Salary not disclosed/);
    assert.doesNotMatch(html, /Job ID|Source board|Application deadline/);
  }
  assert.match(renderJobDetail(job), /href="https:\/\/example\.com\/apply"/);
});

test("public details name the category, subcategories, sources and skills from the feed", () => {
  const job = {
    id: "public-456", title: "Backend Intern", company_name: "Acme",
    location: { text: "Remote, Canada" }, work_mode: "remote",
    job_category: "software_engineering", job_subcategories: ["backend"],
    date_posted: null, published_at: "2026-11-30T15:00:00+00:00",
    skill_tags: ["python", "postgresql"],
    sources: [
      { source: "linkedin", url: "https://linkedin.example/1", direct_url: null },
      { source: "greenhouse", url: "https://boards.example/1", direct_url: "https://acme.example/jobs/1" },
    ],
    description: "## About\n\n- Python\n  - FastAPI",
  };
  const html = renderJobDetail(job);
  assert.match(html, /Software Engineering · Backend/);
  assert.match(html, /Added Nov 30, 2026/);
  assert.match(html, /LinkedIn · Greenhouse/);
  assert.match(html, /Python, PostgreSQL/);
  assert.match(html, /href="https:\/\/acme\.example\/jobs\/1"/);
  assert.match(html, /<h2 class="md-h2">About<\/h2>/);
  assert.match(html, /<ul class="md-ul"><li class="md-li">FastAPI<\/li><\/ul>/);
  assert.match(renderJobCard(job), /Remote · |<span>Remote<\/span>/);
});
