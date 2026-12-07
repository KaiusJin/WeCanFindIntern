import { getJson, sendJson } from "../../shared/lib/http";
import type { AiConfig } from "../settings";
import { preferredLanguage } from "../../shared/lib/language";

export type KnowledgePage = {
  id: string;
  slug: string;
  kind: string;
  title: string;
  body_md: string;
  claim_ids: string[];
  version: number;
  updated_at: string;
};

export type KnowledgePageVersion = {
  page_id: string;
  version: number;
  body_md: string;
  claim_ids: string[];
  change_note: string;
  created_at: string;
};

export type KnowledgeClaim = {
  id: string;
  kind: string;
  subject_key: string;
  statement: string;
  attributes: Record<string, unknown>;
  evidence: string;
  source_type: string;
  confidence: number;
  status: "active" | "pending" | "superseded" | "rejected";
  updated_at: string;
};

export type KnowledgeSkill = {
  skill_key: string;
  display: string;
  category: string;
  level: number;
  evidence_count: number;
  last_used?: string | null;
  claim_ids: string[];
};

export const listWikiPages = () => getJson<KnowledgePage[]>("/api/v1/knowledge/pages");

export const getWikiPage = (slug: string) =>
  getJson<KnowledgePage>(`/api/v1/knowledge/pages/${slug}`);

export const saveWikiPage = (slug: string, title: string, body_md: string, change_note: string) =>
  sendJson<KnowledgePage>(`/api/v1/knowledge/pages/${slug}`, "PUT", {
    title,
    body_md,
    change_note,
  });

export const listWikiPageVersions = (slug: string) =>
  getJson<KnowledgePageVersion[]>(`/api/v1/knowledge/pages/${slug}/versions`);

export const listPendingClaims = () =>
  getJson<KnowledgeClaim[]>("/api/v1/knowledge/claims?status=pending");

export const decideClaim = (claimId: string, decision: "approve" | "reject") =>
  sendJson<KnowledgeClaim>(`/api/v1/knowledge/claims/${encodeURIComponent(claimId)}/decision`, "POST", {
    decision,
  });

export const listWikiSkills = () => getJson<KnowledgeSkill[]>("/api/v1/knowledge/skills");

export const startWikiBuild = (
  config: AiConfig,
  mode: "full" | "incremental" = "full",
  workflowName = "wiki_build",
) =>
  sendJson<{ turn_id: string; session_id: string }>(
    `/api/v1/agent/workflows/start/${encodeURIComponent(workflowName)}`,
    "POST",
    { ...config, input: { mode }, language: preferredLanguage() },
  );
