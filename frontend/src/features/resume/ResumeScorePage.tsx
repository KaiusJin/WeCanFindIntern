import { useRef, useState } from "react";
import { useResumePdf } from "../../shared/career/useResumePdf";
import { useActiveTab } from "../../shared/lib/navigation";
import { showErrorToast } from "../../shared/ui/feedback";
import { revealField } from "../../shared/ui/fieldErrors";
import { extractResumePdf } from "../profile";
import { scoreResume } from "./api";
import { AiFeedback, Breakdown, BulletList, useCommentary } from "./components/Report";
import { DiagnosticSheet } from "./components/DiagnosticSheet";
import { textProblem, type ReadinessResult } from "./model";

type Extracted = { ok?: boolean; text: string; parsing_readiness: ReadinessResult };

export function ResumeScorePage() {
  const tab = useActiveTab();
  const [resumeText, setResumeTextValue] = useState("");
  const [resumeError, setResumeError] = useState<string | null>(null);
  const [sourceOpen, setSourceOpen] = useState(true);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<ReadinessResult | null>(null);
  const uploaded = useRef<{ readiness: ReadinessResult; text: string } | null>(null);
  const reportVersion = useRef(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const commentary = useCommentary("score");

  function resetResult() {
    reportVersion.current += 1;
    setSourceOpen(true);
    setLoading(false);
    setResult(null);
    commentary.invalidate();
  }

  function showResult(next: ReadinessResult) {
    setResult(next);
    setSourceOpen(false);
    if (tab === "tab-ats-score") requestAnimationFrame(() => heading.current?.focus());
  }

  const pdf = useResumePdf<Extracted>({
    extract: extractResumePdf,
    extractingLabel: (file) => `Extracting and checking ${file.name}…`,
    onExtract: async (data) => {
      resetResult();
      uploaded.current = { readiness: data.parsing_readiness, text: data.text };
      setResumeTextValue(data.text);
      setResumeError(null);
      showResult(data.parsing_readiness);
      await commentary.generate({ resume_text: data.text, diagnostic: data.parsing_readiness });
    },
  });

  function setResumeText(value: string) {
    setResumeTextValue(value);
    setResumeError(null);
    pdf.setError(null);
    uploaded.current = null;
    resetResult();
  }

  function reset() {
    pdf.reset();
    setResumeTextValue("");
    setResumeError(null);
    uploaded.current = null;
    resetResult();
  }

  async function run() {
    const text = resumeText.trim();
    const problem = textProblem(text, "Paste your resume text or upload a PDF.");
    if (problem) {
      setResumeError(problem);
      revealField("ats-score-resume-text");
      return;
    }
    const version = ++reportVersion.current;
    setLoading(true);
    setResult(null);
    try {
      const saved = uploaded.current;
      const next = saved && text === saved.text.trim() ? saved.readiness : await scoreResume(text);
      if (version !== reportVersion.current) return;
      setLoading(false);
      showResult(next);
      await commentary.generate({ resume_text: text, diagnostic: next });
    } catch (error) {
      if (version !== reportVersion.current) return;
      resetResult();
      showErrorToast(error, { title: "Resume ATS scoring failed" });
    }
  }

  const method = result ? [result.mode === "pdf_layout" ? "PDF layout analysis" : "Text analysis", result.confidence && `${result.confidence} confidence`]
    .filter(Boolean).join(" · ") : "";

  return (
    <DiagnosticSheet mode="score" sourceOpen={sourceOpen} setSourceOpen={setSourceOpen} pdf={pdf} onRemovePdf={reset}
      resumeText={resumeText} setResumeText={setResumeText} resumeError={resumeError} loading={loading} onReset={reset} onRun={() => void run()}>
      <article id="ats-readiness-result" className="diagnostic-report" aria-labelledby="ats-score-report-heading" hidden={!result}>
        <h2 id="ats-score-report-heading" tabIndex={-1} ref={heading}>Readability report</h2>
        <div className="score-card-header">
          <div className="report-score">
            <span className="score-number" id="ats-readiness-score">{result?.score ?? 0}</span>
            <span className="score-max">/100</span>
          </div>
          <div className="score-meta-text">
            <span className="score-level-pill" id="ats-readiness-level">{result?.level ?? "Readiness"}</span>
            <p className="score-summary-text" id="ats-readiness-summary">{result?.summary}</p>
          </div>
        </div>
        <p id="ats-readiness-method" className="muted-copy">{method}</p>
        <div className="report-block">
          <h3>Parsing issues</h3>
          <BulletList id="ats-readiness-issues" items={result?.issues?.length ? result.issues : ["No material parsing issues detected."]} />
          <p id="ats-readiness-limitations" className="muted-copy">{(result?.limitations || []).join(" ")}</p>
        </div>
        <div className="report-block">
          <h3>Score breakdown</h3>
          <Breakdown id="ats-readiness-breakdown" items={result?.breakdown} />
        </div>
        <AiFeedback prefix="ats-score" status={commentary.status} commentary={commentary.commentary} />
      </article>
    </DiagnosticSheet>
  );
}
