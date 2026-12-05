import { loadJob, searchJobs } from "../jobs";
import { loadWaterlooJob, searchWaterlooJobs } from "../waterlooworks";
import { jobContext, type Posting } from "../../shared/posting";
import type { AgentJob } from "./model";

export async function loadPosting(job: AgentJob, signal: AbortSignal): Promise<Posting> {
  return job.source === "waterloo_work"
    ? { kind: "waterlooworks", job: await loadWaterlooJob(job.job_id, signal) }
    : { kind: "public", job: await loadJob(job.job_id, signal) };
}
export async function searchAttachments(query: string, signal: AbortSignal) {
  const params = new URLSearchParams({ limit: "50" });
  if (query.trim()) params.set("query", query.trim());
  const results = await Promise.allSettled([searchJobs(params, signal), searchWaterlooJobs(params, signal)]);
  const jobs: AgentJob[] = [];
  const [publicResult, waterlooResult] = results;
  if (publicResult.status === "fulfilled") jobs.push(...publicResult.value.items.map((job) => ({ job_id: job.id, source: "public" as const, title: job.title, company: job.company_name, location: job.location?.text || undefined })));
  if (waterlooResult.status === "fulfilled") jobs.push(...waterlooResult.value.items.map((job) => ({ job_id: String(job.source_job_id), source: "waterloo_work" as const, title: job.title, company: job.organization, location: job.location_text || undefined })));
  return { jobs, unavailable: results.every((result) => result.status === "rejected") };
}
export const loadAttachment = async (job: AgentJob, signal: AbortSignal) => jobContext(await loadPosting(job, signal));
