export type Stage = "interested" | "applied" | "interview" | "offer" | "rejected" | string;

export type Application = {
  id: string;
  title: string;
  company_name: string;
  stage: Stage;
  source?: string;
  origin_type?: "custom" | "platform_bookmark" | string;
  location_text?: string | null;
  work_mode?: string | null;
  salary_text?: string | null;
  job_url?: string | null;
  job_description?: string | null;
  applied_at?: string | null;
  application_deadline?: string | null;
  external_status?: string | null;
  updated_at: string;
};

export type Stats = {
  total?: number; interested_count?: number; applied_count?: number; interview_count?: number;
  offer_count?: number; rejected_count?: number; response_rate_percent?: number;
};

export type ApplicationPage = { items: Application[]; stats: Stats; total: number; total_pages: number };
export type ApplicationEvent = { event_type?: string; title?: string; details?: string | null; occurred_at?: string };

/** Editable fields of an application, as form text. */
export type RecordValues = {
  stage: string; appliedAt: string; company: string; title: string; location: string; workMode: string;
  source: string; deadline: string; salary: string; url: string; description: string;
};
export type RecordField = keyof RecordValues;

export const emptyRecord = (): RecordValues => ({
  stage: "interested", appliedAt: "", company: "", title: "", location: "", workMode: "",
  source: "other", deadline: "", salary: "", url: "", description: "",
});

export function toDateInput(value?: string | null): string {
  return value ? String(value).slice(0, 10) : "";
}

/** A date input value as noon UTC-ish local time, so the day never shifts. */
export function dateIso(value: string): string | null {
  return value ? new Date(`${value}T12:00:00`).toISOString() : null;
}

export function recordValues(app: Application): RecordValues {
  return {
    stage: app.stage,
    appliedAt: toDateInput(app.applied_at),
    company: app.company_name || "",
    title: app.title || "",
    location: app.location_text || "",
    workMode: app.work_mode || "",
    source: app.source || "other",
    deadline: toDateInput(app.application_deadline),
    salary: app.salary_text || "",
    url: app.job_url || "",
    description: app.job_description || "",
  };
}

/** The job fields of a record as the API expects them. */
export function jobPayload(values: RecordValues) {
  return {
    company_name: values.company.trim(),
    title: values.title.trim(),
    location_text: values.location.trim() || null,
    work_mode: values.workMode || null,
    salary_text: values.salary.trim() || null,
    application_deadline: values.deadline || null,
    source: values.source,
    job_url: values.url.trim() || null,
    job_description: values.description.trim() || null,
  };
}

export function isApplicationLink(value: string): boolean {
  try {
    return ["http:", "https:"].includes(new URL(value).protocol);
  } catch {
    return false;
  }
}

/** Problems with the job fields, in form order. */
export function recordErrors(values: RecordValues, { jobFields = true } = {}): Partial<Record<RecordField, string>> {
  const errors: Partial<Record<RecordField, string>> = {};
  if (jobFields) {
    for (const [field, missing] of [["company", "Enter a company name."], ["title", "Enter a job title."]] as const) {
      const value = values[field].trim();
      if (!value) errors[field] = missing;
      else if (value.length > 255) errors[field] = "Use 255 characters or fewer.";
    }
    if (values.url.trim() && !isApplicationLink(values.url.trim())) errors.url = "Enter a complete http or https link.";
  }
  return errors;
}

export function trackerDate(value?: string | null, fallback = "—"): string {
  if (!value) return fallback;
  const date = new Date(value.length === 10 ? `${value}T12:00:00` : value);
  return Number.isNaN(date.getTime()) ? fallback : new Intl.DateTimeFormat("en-CA", { month: "short", day: "numeric", year: "numeric" }).format(date);
}

export const STAGE_FILTERS = [
  ["", "All applications", "total"],
  ["interested", "Interested", "interested_count"],
  ["applied", "Applied", "applied_count"],
  ["interview", "Interviews", "interview_count"],
  ["offer", "Offers", "offer_count"],
  ["rejected", "Rejected", "rejected_count"],
] as const;

export const SORTS = [
  { value: "updated:desc", label: "Updated" },
  { value: "applied:desc", label: "Date applied" },
  { value: "company:asc", label: "Company A–Z" },
];

export const WORK_MODES = [
  { value: "hybrid", label: "Hybrid" },
  { value: "remote", label: "Remote" },
  { value: "onsite", label: "In-person" },
];
export const ALL_WORK_MODES = [{ value: "", label: "Not specified" }, ...WORK_MODES, { value: "unknown", label: "Unknown" }];
