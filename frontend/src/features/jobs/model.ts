import type { DesktopSyncStatus } from "../../shared/lib/desktop";
import { countryLabel, label, regionLabel, skillLabel, workModeLabel } from "../../shared/lib/format";
import type { FacetOption } from "../../shared/posting";

export type FacetKey = "recruiting-term" | "country" | "region" | "city" | "work-mode" | "category" | "skill";

export const FACET_PARAMS: Record<FacetKey, string> = {
  "recruiting-term": "recruiting_term",
  country: "country",
  region: "region",
  city: "city",
  "work-mode": "work_mode",
  category: "category",
  skill: "skill",
};

export type PublicSort = "newest" | "relevance" | "salary_desc";

export const PUBLIC_SORTS: { value: PublicSort; label: string }[] = [
  { value: "newest", label: "Newest" },
  { value: "relevance", label: "Relevance" },
  { value: "salary_desc", label: "Highest pay" },
];

export type JobFilters = {
  query: string;
  location: string;
  facets: Record<FacetKey, string[]>;
  hasSalary: boolean;
  hourlyMin: string;
  hourlyMax: string;
  sort: PublicSort;
  semantic: boolean;
};

export const emptyFilters = (): JobFilters => ({
  query: "",
  location: "",
  facets: { "recruiting-term": [], country: [], region: [], city: [], "work-mode": [], category: [], skill: [] },
  hasSalary: false,
  hourlyMin: "",
  hourlyMax: "",
  sort: "newest",
  semantic: false,
});

export function filterParams(filters: JobFilters): URLSearchParams {
  const params = new URLSearchParams();
  if (filters.query.trim()) params.set("query", filters.query.trim());
  if (filters.location.trim()) params.set("location", filters.location.trim());
  for (const [key, param] of Object.entries(FACET_PARAMS) as [FacetKey, string][]) {
    filters.facets[key].forEach((value) => params.append(param, value));
  }
  if (filters.hasSalary) params.set("has_salary", "true");
  if (filters.hourlyMin.trim() !== "") params.set("hourly_salary_min", filters.hourlyMin.trim());
  if (filters.hourlyMax.trim() !== "") params.set("hourly_salary_max", filters.hourlyMax.trim());
  if (filters.sort && filters.sort !== "newest") params.set("sort", filters.sort);
  if (filters.semantic) params.set("semantic", "true");
  return params;
}

/** How many filters beyond the keyword search, sort, and semantic toggle are in use. */
export function filterCount(params: URLSearchParams): number {
  return [...params.keys()].filter((key) => key !== "query" && key !== "sort" && key !== "semantic").length;
}

export function facetLabel(key: FacetKey, value: string): string {
  if (key === "work-mode") return workModeLabel(value);
  if (key === "skill") return skillLabel(value);
  if (key === "category") return label(value);
  if (key === "country") return countryLabel(value);
  if (key === "region") return regionLabel(value);
  return value;
}

/** Pay range problems, keyed by bound. */
export function payErrors(min: string, max: string): { min?: string; max?: string } {
  const errors: { min?: string; max?: string } = {};
  const low = min.trim() === "" ? null : Number(min);
  const high = max.trim() === "" ? null : Number(max);
  if (low !== null && (!Number.isFinite(low) || low < 0)) errors.min = "Enter a number of zero or more.";
  if (high !== null && (!Number.isFinite(high) || high < 0)) errors.max = "Enter a number of zero or more.";
  else if (high !== null && low !== null && Number.isFinite(low) && low > high) errors.max = "Maximum must be at least the minimum.";
  return errors;
}

export type Facets = {
  last_updated_at?: string;
  recruiting_terms?: FacetOption[];
  job_categories?: FacetOption[];
  skills?: FacetOption[];
  work_modes?: FacetOption[];
  countries?: FacetOption[];
  regions?: FacetOption[];
  cities?: FacetOption[];
};

/** Facet options plus any selected values the facets no longer list (the map can select empty regions). */
export function withSelected(options: FacetOption[] = [], selected: string[]): FacetOption[] {
  const missing = selected.filter((value) => !options.some((option) => option.value === value));
  return [...options, ...missing.map((value) => ({ value, count: 0 }))];
}


/** What the job list says about the desktop app's background job sync. */
export function jobSyncStatusView(sync: DesktopSyncStatus | null | undefined): { hidden: boolean; state: string; text: string; title?: string } {
  if (!sync?.enabled) return { hidden: true, state: "disabled", text: "" };
  if (sync.running) return { hidden: false, state: "running", text: "Syncing public jobs…" };
  const result = sync.last_result;
  if (!result) return { hidden: true, state: "idle", text: "" };
  if (result.status === "success") return { hidden: false, state: "success", text: `Public jobs up to date · v${result.version}` };
  return { hidden: true, state: "failed", text: "", title: result.error_summary || sync.last_error || "Unknown sync error" };
}
