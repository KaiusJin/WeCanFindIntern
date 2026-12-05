export type BreakdownItem = { label: string; status: string; earned?: number; maximum?: number; evidence?: string[] };

export type ReadinessResult = {
  score: number;
  level: string;
  summary: string;
  mode?: string;
  confidence?: string;
  breakdown?: BreakdownItem[];
  issues?: string[];
  limitations?: string[];
};

export type Requirement = { requirement: string; status?: string; resume_evidence?: string; job_evidence?: string };

export type MatchResult = {
  score: number;
  insufficient_evidence?: boolean;
  level: string;
  summary: string;
  breakdown?: BreakdownItem[];
  matched?: Requirement[];
  missing?: Requirement[];
  partial_matches?: Requirement[];
  unknowns?: Requirement[];
  eligibility_flags?: string[];
  suggestions?: string[];
};

export type Commentary = { summary: string; strengths?: string[]; improvements?: string[] };

/** The validation message for a diagnostic input, or null when it can be sent. */
export function textProblem(value: string, emptyMessage: string): string | null {
  if (!value) return emptyMessage;
  return Array.from(value).length > 120000 ? "Shorten this text to 120,000 characters or less." : null;
}
