import type { CriterionResult } from "../model";

const VERDICT_ICON: Record<string, string> = { met: "✓", partial: "◐", missed: "✕" };

export function CriteriaResults({ results }: { results: CriterionResult[] }) {
  return results.map((result, index) => (
    <div key={index} className={`criterion-result criterion-${result.verdict || "missed"}`}>
      <span className="criterion-verdict">{VERDICT_ICON[result.verdict || ""] || "✕"}</span>
      <span className="criterion-text"><strong>{result.criterion || ""}</strong>{result.note ? ` — ${result.note}` : ""}</span>
    </div>
  ));
}
