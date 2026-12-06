// Job postings from the public feed and from WaterlooWorks, read the same way by the board.
import type { JobContext } from "../events";
import { formatDate, formatSalary, label, sourceNames, workModeLabel, type Salary } from "../lib/format";

export type PublicJob = {
  id: string;
  title: string;
  company_name?: string;
  location?: { text?: string | null } | null;
  work_mode?: string | null;
  recruiting_term?: { display_name?: string | null } | null;
  salary?: Salary | null;
  date_posted?: string | null;
  published_at?: string | null;
  job_category?: string | null;
  job_subcategories?: string[] | null;
  sources?: { source: string; url?: string | null; direct_url?: string | null }[] | null;
  skill_tags?: string[] | null;
  description?: string | null;
};

export type WaterlooWorksJob = {
  source_job_id: string;
  title: string;
  organization?: string;
  location_text?: string | null;
  work_mode?: string | null;
  boards?: string[] | null;
  board_labels?: Record<string, string> | null;
  salary?: Salary | null;
  application_deadline?: string | null;
  submitted_application_deadline?: string | null;
  opportunity_type?: string | null;
  job_category?: string | null;
  application_status?: string | null;
  application_openings?: string | null;
  application_url?: string | null;
  source_url?: string | null;
  skill_tags?: string[] | null;
  description?: string | null;
};

export type Posting = { kind: "public"; job: PublicJob } | { kind: "waterlooworks"; job: WaterlooWorksJob };

/** The fields every view of a posting shows, whatever its source. */
export function postingFields(posting: Posting) {
  if (posting.kind === "waterlooworks") {
    const { job } = posting;
    // Submitted applications is a filter, not a posting board.
    const boards = (job.boards || []).filter((board) => board !== "applications");
    return {
      id: job.source_job_id,
      company: job.organization,
      location: job.location_text,
      board: boards.map((board) => job.board_labels?.[board] || label(board)).join(" · "),
      deadline: job.submitted_application_deadline || job.application_deadline,
      term: undefined as string | undefined,
    };
  }
  const { job } = posting;
  return {
    id: job.id,
    company: job.company_name,
    location: job.location?.text,
    board: undefined as string | undefined,
    deadline: undefined as string | null | undefined,
    term: job.recruiting_term?.display_name || undefined,
  };
}

export const postingId = (posting: Posting) => postingFields(posting).id;

export function buildJobContextText({ title, company, location, workMode, recruitingTerm, sourceJobId, applicationDeadline, description }: {
  title?: string; company?: string; location?: string | null; workMode?: string | null; recruitingTerm?: string | null;
  sourceJobId?: string; applicationDeadline?: string | null; description?: string | null;
}): string {
  const metadata = [`Location: ${location || "Unspecified"}`, `Work Mode: ${workModeLabel(workMode)}`];
  if (recruitingTerm) metadata.push(`Recruiting Term: ${recruitingTerm}`);
  if (sourceJobId) metadata.push(`WaterlooWorks Job ID: ${sourceJobId}`);
  if (applicationDeadline) metadata.push(`Application Deadline: ${applicationDeadline}`);
  return `${title || "Role"} at ${company || "Company"}\n\n${metadata.join("\n")}\n\nDescription:\n${description || ""}`;
}

/** What career tools and the assistant receive for a posting. */
export function jobContext(posting: Posting): JobContext {
  if (posting.kind === "waterlooworks") {
    const { job } = posting;
    const deadline = job.submitted_application_deadline || job.application_deadline;
    return {
      id: String(job.source_job_id),
      source: "waterloo_work",
      title: job.title,
      company: job.organization || "",
      location: job.location_text || undefined,
      workMode: job.work_mode || undefined,
      applicationDeadline: deadline,
      jd: buildJobContextText({
        title: job.title, company: job.organization, location: job.location_text, workMode: job.work_mode,
        sourceJobId: job.source_job_id, applicationDeadline: deadline, description: job.description,
      }),
    };
  }
  const { job } = posting;
  return {
    id: String(job.id),
    source: "public",
    title: job.title,
    company: job.company_name || "",
    location: job.location?.text || undefined,
    workMode: job.work_mode || undefined,
    jd: buildJobContextText({
      title: job.title, company: job.company_name, location: job.location?.text, workMode: job.work_mode,
      recruitingTerm: job.recruiting_term?.display_name, description: job.description,
    }),
  };
}

/** date_posted is the board's own date; without it the feed's publish time is when the job was first found. */
export function postedText(job: PublicJob): string {
  if (job.date_posted) return `Posted ${formatDate(job.date_posted)}`;
  return job.published_at ? `Added ${formatDate(job.published_at)}` : "";
}

/** Distinct links a candidate can apply through. */
export function applyLinks(posting: Posting): URL[] {
  const links = posting.kind === "waterlooworks"
    ? [posting.job.application_url || posting.job.source_url]
    : (posting.job.sources || []).map((source) => source.direct_url || source.url);
  return [...new Set(links.filter(Boolean) as string[])].flatMap((link) => {
    try {
      const url = new URL(link);
      return ["http:", "https:", "mailto:"].includes(url.protocol) ? [url] : [];
    } catch {
      return [];
    }
  });
}

export function cardFields(posting: Posting) {
  const fields = postingFields(posting);
  const { job } = posting;
  const waterloo = posting.kind === "waterlooworks";
  // Skip the work mode when the location already says it (a location of just "Remote").
  const knownMode = job.work_mode && job.work_mode !== "unknown" && workModeLabel(job.work_mode).toLowerCase() !== String(fields.location || "").trim().toLowerCase()
    ? workModeLabel(job.work_mode) : "";
  const salary = formatSalary(job.salary);
  const date = posting.kind === "public" ? posting.job.date_posted || posting.job.published_at : null;
  return {
    ...fields,
    locationNote: waterloo ? workModeLabel(job.work_mode) : [knownMode, fields.term].filter(Boolean).join(" · "),
    salary: waterloo || salary !== "Salary not disclosed" ? salary : "",
    date: date ? formatDate(date) : "",
  };
}

export function detailFields(posting: Posting) {
  const fields = postingFields(posting);
  const { job } = posting;
  const waterloo = posting.kind === "waterlooworks";
  const eyebrow = (waterloo
    ? [posting.job.opportunity_type, posting.job.job_category]
    : [posting.job.job_category, ...(posting.job.job_subcategories || [])])
    .filter((value) => value && value !== "unknown" && value !== "other").map((value) => label(value)).join(" · ");
  const facts: { label: string; value?: string | null }[] = [
    { label: "Location", value: fields.location },
    { label: "Work mode", value: workModeLabel(job.work_mode) },
    { label: "Salary", value: formatSalary(job.salary) },
  ];
  if (posting.kind === "waterlooworks") {
    facts.push({ label: "Application deadline", value: fields.deadline }, { label: "Source board", value: fields.board });
    if (posting.job.application_openings) facts.push({ label: "Openings", value: posting.job.application_openings });
    if (posting.job.application_status) facts.push({ label: "Application status", value: posting.job.application_status });
  } else {
    facts.push({ label: "Recruiting term", value: fields.term }, { label: "Listed on", value: sourceNames(posting.job.sources) });
  }
  return {
    ...fields,
    eyebrow,
    meta: posting.kind === "waterlooworks" ? `Job ID ${fields.id}` : postedText(posting.job),
    facts,
    skills: (job.skill_tags || []).slice(0, 15),
  };
}
