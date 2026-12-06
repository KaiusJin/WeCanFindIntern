// WaterlooWorks import status and the filters of its job board.
import { formatRelativeTime, label, workModeLabel } from "../../shared/lib/format";
import type { FacetOption } from "../../shared/posting";

export type BoardStatus = "pending" | "collecting" | "completed" | "failed";

export type SyncBoard = {
  name: string;
  label?: string | null;
  status: BoardStatus;
  posting_inserted_count?: number;
  posting_known_count?: number;
  stored_count?: number;
};

export type SyncStatus = {
  status: string;
  message?: string | null;
  browser_open?: boolean;
  unique_job_count?: number;
  posting_inserted_count?: number;
  posting_known_count?: number;
  board_failed_count?: number;
  application_count?: number;
  last_tracker_update_at?: string | null;
  last_job_update_at?: string | null;
  boards?: SyncBoard[];
};

/** The browser is open on WaterlooWorks and nothing is running. */
export const READY_STATUSES = new Set(["ready", "completed", "partial"]);
const BUSY_STATUSES = new Set(["browser_starting", "waiting_for_login", "waiting_for_job_page", "collecting", "importing", "syncing_applications"]);
const ACTION_STATUSES = new Set(["browser_starting", "collecting", "importing", "syncing_applications"]);
const COLLECTING = new Set(["collecting", "importing"]);
const FINISHED = new Set(["completed", "partial"]);

export const DEFAULT_BOARDS = ["full_cycle", "employer_student_direct", "graduating", "contract", "campus"];

export const isReady = (status: SyncStatus) => Boolean(status.browser_open) && READY_STATUSES.has(status.status);
export const isBusy = (status: SyncStatus) => BUSY_STATUSES.has(status.status);

const seen = (counts: { posting_inserted_count?: number; posting_known_count?: number }) =>
  Number(counts.posting_inserted_count || 0) + Number(counts.posting_known_count || 0);

export function statusView(status: SyncStatus) {
  const actionBusy = ACTION_STATUSES.has(status.status);
  const launch = actionBusy
    ? status.status === "browser_starting" ? "Opening WaterlooWorks…" : "Syncing WaterlooWorks…"
    : isReady(status) ? "Sync WaterlooWorks"
    : status.browser_open ? "Open / check WaterlooWorks ↗" : "Log into WaterlooWorks ↗";
  return {
    launch,
    launchDisabled: actionBusy,
    stored: Number(status.unique_job_count || 0).toLocaleString(),
    processed: seen(status).toLocaleString(),
    applications: Number(status.application_count || 0).toLocaleString(),
    failedBoards: Number(status.board_failed_count || 0).toLocaleString(),
    trackerUpdated: status.status === "syncing_applications" ? "Updating Tracker…"
      : status.last_tracker_update_at ? `Tracker updated ${formatRelativeTime(status.last_tracker_update_at)}` : "Tracker not updated yet",
    jobsUpdated: COLLECTING.has(status.status) ? "Updating…"
      : status.last_job_update_at ? `Updated ${formatRelativeTime(status.last_job_update_at)}` : "Not updated yet",
    jobsUpdatedTitle: status.last_job_update_at
      ? `Last WaterlooWorks job sync: ${new Date(status.last_job_update_at).toLocaleString()}` : "Last WaterlooWorks job sync time",
  };
}

const BOARD_STATES: Record<BoardStatus, [mark: string, label: string]> = {
  pending: ["…", "Pending"],
  collecting: ["…", "Collecting…"],
  completed: ["✓", "Completed"],
  failed: ["✗", "Failed"],
};

/** Rows of the sync dialog's board list, in the dialog's fixed order. */
export function boardRows(status: SyncStatus | null) {
  return DEFAULT_BOARDS.map((name) => {
    const board = status?.boards?.find((item) => item.name === name);
    const state = board?.status || "pending";
    const [mark, stateLabel] = BOARD_STATES[state] || ["…", state];
    return { name, label: board?.label || name, count: `${seen(board || {}).toLocaleString()} jobs`, state, mark, stateLabel };
  });
}

/** Board sources to filter by: the imported boards plus submitted applications. */
export function boardOptions(status: SyncStatus | null): FacetOption[] {
  return [
    ...(status?.boards || []).map((board) => ({ value: board.name, count: board.stored_count ?? seen(board) })),
    { value: "applications", count: Number(status?.application_count || 0) },
  ];
}

export function boardLabel(status: SyncStatus | null, value: string): string {
  if (value === "applications") return "Submitted applications";
  return status?.boards?.find((board) => board.name === value)?.label || value;
}

/** What changed between two polls that the page must act on. */
export function transition(previous: string, next: string) {
  return {
    applicationsSynced: previous === "syncing_applications" && FINISHED.has(next),
    jobsCollected: COLLECTING.has(previous) && FINISHED.has(next),
    collectFailed: COLLECTING.has(previous) && next === "failed",
  };
}

export const OPPORTUNITY_TYPES: FacetOption[] = ["internship", "co_op", "new_grad", "apprenticeship", "regular", "contract", "temporary", "seasonal"]
  .map((value) => ({ value }));
const OPPORTUNITY_LABELS: Record<string, string> = { co_op: "Co-op", new_grad: "New grad" };
export const opportunityLabel = (value: string) => OPPORTUNITY_LABELS[value] || label(value);

export const WORK_MODES: FacetOption[] = ["remote", "hybrid", "onsite", "unknown"].map((value) => ({ value }));
export const workModeFilterLabel = (value: string) => value === "unknown" ? "Work mode not specified" : workModeLabel(value);

export const CATEGORIES = [
  ["", "All categories"], ["software_engineering", "Software engineering"], ["data_ai", "Data & AI"], ["cybersecurity", "Cybersecurity"],
  ["cloud_devops", "Cloud & DevOps"], ["qa_testing", "QA & testing"], ["product_design", "Product design"],
  ["product_management", "Product management"], ["it_support", "IT support"], ["hardware_embedded", "Hardware & embedded"],
  ["research", "Research"], ["business_operations", "Business operations"], ["finance", "Finance"], ["marketing_sales", "Marketing & sales"],
  ["human_resources", "Human resources"], ["healthcare", "Healthcare"], ["education", "Education"], ["skilled_trades", "Skilled trades"],
  ["engineering", "Engineering"], ["architecture_planning", "Architecture & planning"], ["legal", "Legal"],
  ["customer_service", "Customer service"], ["supply_chain", "Supply chain"], ["administrative", "Administrative"], ["other", "Other"],
].map(([value, text]) => ({ value, label: text }));

export type WaterlooSort = "newest" | "relevance" | "deadline_asc" | "salary_desc";

export const WATERLOO_SORTS: { value: WaterlooSort; label: string }[] = [
  { value: "newest", label: "Newest" },
  { value: "relevance", label: "Relevance" },
  { value: "deadline_asc", label: "Deadline soonest" },
  { value: "salary_desc", label: "Highest pay" },
];

export type TextFilter = "company" | "skill" | "country" | "region" | "city" | "postedAfter";

export type WaterlooFilters = {
  query: string;
  location: string;
  boards: string[];
  workModes: string[];
  opportunityTypes: string[];
  category: string;
  sort: WaterlooSort;
  semantic: boolean;
} & Record<TextFilter, string>;

export const emptyFilters = (): WaterlooFilters => ({
  query: "", location: "", boards: [], workModes: [], opportunityTypes: [], category: "", sort: "newest", semantic: false,
  company: "", skill: "", country: "", region: "", city: "", postedAfter: "",
});

/** Filters set in the sheet; the search box, location, sort and semantic toggle are not counted. */
export function filterCount(filters: WaterlooFilters): number {
  const texts: TextFilter[] = ["company", "skill", "country", "region", "city", "postedAfter"];
  return filters.boards.length + filters.workModes.length + filters.opportunityTypes.length
    + texts.filter((key) => filters[key].trim()).length + (filters.category ? 1 : 0);
}

export function filterParams(filters: WaterlooFilters): URLSearchParams {
  const params = new URLSearchParams();
  const set = (key: string, value: string) => { if (value.trim()) params.set(key, value.trim()); };
  set("query", filters.query);
  set("location", filters.location);
  filters.boards.forEach((value) => params.append("board", value));
  filters.workModes.forEach((value) => params.append("work_mode", value));
  filters.opportunityTypes.forEach((value) => params.append("opportunity_type", value));
  set("company", filters.company);
  set("skill", filters.skill);
  set("category", filters.category);
  set("country", filters.country);
  set("region", filters.region);
  set("city", filters.city);
  set("posted_after", filters.postedAfter);
  if (filters.sort && filters.sort !== "newest") params.set("sort", filters.sort);
  if (filters.semantic) params.set("semantic", "true");
  return params;
}
