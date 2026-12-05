export type Question = {
  question: string;
  category?: string;
  category_label?: string;
  evaluation_criteria?: string[];
  eval_criteria?: string[];
};

export type CriterionResult = { criterion?: string; verdict?: "met" | "partial" | "missed" | string; note?: string };

export type Analysis = {
  ok?: boolean;
  error?: string;
  score?: number;
  summary?: string;
  star_feedback?: string;
  transcript?: string;
  transcript_language?: string;
  answer_duration_seconds?: number;
  criteria_results?: CriterionResult[];
  timeline?: { section?: string; type?: string; observation?: string }[];
  advice?: string[];
};

export type Response = { text: string; recordedBlob: Blob | null; recordingDurationSeconds: number; analysis: Analysis | null };

export const emptyResponse = (): Response => ({ text: "", recordedBlob: null, recordingDurationSeconds: 0, analysis: null });

export type Trend = { session_count?: number; answer_count?: number; average_score?: number; answered_sessions?: number; improvement?: number };

export type SessionSummary = { id: string; created_at: string; provider: string; question_count: number; answer_count: number; avg_score?: number };

export type SessionDetail = {
  job_description?: string;
  questions?: Question[];
  answers?: ({ question_index: number; score?: number; summary?: string; criteria_results?: CriterionResult[] })[];
};

// Compact stepper labels keyed by question category.
const STEP_LABELS: Record<string, string> = {
  intro: "Self Intro",
  experience: "Work Experience",
  experience_followup: "Experience Probe",
  project: "Project Deep-Dive",
  project_followup: "Project Probe",
};

export function stepLabel(question: Question, index: number): string {
  return (question.category && STEP_LABELS[question.category]) || (question.category_label || `Q${index + 1}`).replace(/^\d+\.\s*/, "");
}

export function performanceLabel(score: number): string {
  return score >= 80 ? "Strong Performance" : score >= 60 ? "Solid Performance" : "Needs Practice";
}

export function formatElapsed(seconds: number): string {
  return `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
}
