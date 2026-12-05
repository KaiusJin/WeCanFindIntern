import { useEffect, useRef, useState } from "react";
import { CareerEditor } from "../../shared/career/CareerFields";
import { useResumePdf } from "../../shared/career/useResumePdf";
import { useActiveTab } from "../../shared/lib/navigation";
import { useStore } from "../../shared/lib/store";
import { showErrorToast } from "../../shared/ui/feedback";
import { revealField } from "../../shared/ui/fieldErrors";
import { extractResumePdf } from "../profile";
import { matchResume } from "./api";
import { AiFeedback, Breakdown, BulletList, useCommentary } from "./components/Report";
import { DiagnosticSheet } from "./components/DiagnosticSheet";
import { textProblem, type MatchResult } from "./model";
import { incomingJob } from "./store";

export function JobMatchPage() {
  const tab = useActiveTab();
  const incoming = useStore(incomingJob);
  const [resumeText, setResumeTextValue] = useState("");
  const [jobText, setJobTextValue] = useState("");
  const [errors, setErrors] = useState<{ resume?: string | null; job?: string | null }>({});
  const [sourceOpen, setSourceOpen] = useState(true);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<MatchResult | null>(null);
  const reportVersion = useRef(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const commentary = useCommentary("match");

  function resetResult() {
    reportVersion.current += 1;
    setSourceOpen(true);
    setLoading(false);
    setResult(null);
    commentary.invalidate();
  }

  const pdf = useResumePdf({
    extract: extractResumePdf,
    extractingLabel: (file) => `Extracting and checking ${file.name}…`,
    onExtract: (data) => {
      setResumeTextValue(data.text);
      setErrors((current) => ({ ...current, resume: null }));
      resetResult();
    },
  });

  // A job sent from a posting fills the description and asks for the resume next.
  useEffect(() => {
    if (!incoming) return;
    setJobTextValue(incoming.job.jd);
    setErrors((current) => ({ ...current, job: null }));
    resetResult();
    requestAnimationFrame(() => document.getElementById("ats-match-resume-text")?.focus());
  }, [incoming]);

  function setResumeText(value: string) {
    setResumeTextValue(value);
    setErrors((current) => ({ ...current, resume: null }));
    pdf.setError(null);
    resetResult();
  }

  function setJobText(value: string) {
    setJobTextValue(value);
    setErrors((current) => ({ ...current, job: null }));
    resetResult();
  }

  function removePdf() {
    pdf.reset();
    setResumeTextValue("");
    resetResult();
  }

  function reset() {
    removePdf();
    setJobTextValue("");
    setErrors({});
  }

  async function run() {
    const resume = resumeText.trim();
    const job = jobText.trim();
    const resumeProblem = textProblem(resume, "Paste your resume text or upload a PDF.");
    const jobProblem = textProblem(job, "Paste the job description you want to compare.");
    setErrors({ resume: resumeProblem, job: jobProblem });
    if (resumeProblem || jobProblem) {
      revealField(resumeProblem ? "ats-match-resume-text" : "ats-match-jd-text");
      return;
    }
    const version = ++reportVersion.current;
    setLoading(true);
    setResult(null);
    try {
      const next = await matchResume(resume, job);
      if (version !== reportVersion.current) return;
      setLoading(false);
      setResult(next);
      setSourceOpen(false);
      if (tab === "tab-ats-match") requestAnimationFrame(() => heading.current?.focus());
      await commentary.generate({ resume_text: resume, job_description: job, diagnostic: next });
    } catch (error) {
      if (version !== reportVersion.current) return;
      resetResult();
      showErrorToast(error, { title: "Job match calculation failed" });
    }
  }

  const gaps = result ? [...(result.missing || []), ...(result.partial_matches || []), ...(result.unknowns || [])] : [];
  const eligibility = result?.eligibility_flags || [];

  return (
    <DiagnosticSheet mode="match" sourceOpen={sourceOpen} setSourceOpen={setSourceOpen} pdf={pdf} onRemovePdf={removePdf}
      resumeText={resumeText} setResumeText={setResumeText} resumeError={errors.resume ?? null} loading={loading}
      onReset={reset} onRun={() => void run()}
      extraEditors={<>
        <label className="field-label" htmlFor="ats-match-jd-text">Target job description</label>
        <CareerEditor id="ats-match-jd-text" className="career-textarea" rows={5}
          placeholder="Paste a description or open Job Match from a job posting…" value={jobText} onChange={setJobText} error={errors.job} />
      </>}>
      <article id="ats-match-result" className="diagnostic-report" aria-labelledby="ats-match-report-heading" hidden={!result}>
        <h2 id="ats-match-report-heading" tabIndex={-1} ref={heading}>Match report</h2>
        <div className="score-card-header">
          <div className="report-score">
            <span className="score-number" id="ats-match-score">{result ? (result.insufficient_evidence ? "—" : result.score) : 0}</span>
            <span className="score-max">/100</span>
          </div>
          <div className="score-meta-text">
            <span className="score-level-pill" id="ats-match-level">{result?.level ?? "Match level"}</span>
            <p className="score-summary-text" id="ats-match-summary">{result?.summary}</p>
          </div>
        </div>
        <div className="report-block">
          <h3>Score breakdown</h3>
          <Breakdown id="ats-match-breakdown" items={result?.breakdown} />
        </div>
        <div className="report-block">
          <h3>Matched evidence</h3>
          <div id="ats-match-evidence" className="tag-badges-grid">
            {result?.matched?.length
              ? result.matched.map((item, index) => <span key={index} className="tag" title={item.resume_evidence || ""}>{item.requirement}</span>)
              : <span className="muted-copy">No direct requirement evidence matched.</span>}
          </div>
        </div>
        <div className="report-block">
          <h3>Missing or partial requirements</h3>
          <div id="ats-match-gaps" className="tag-badges-grid gap-grid">
            {gaps.length
              ? gaps.map((item, index) => <span key={index} className="tag" title={item.job_evidence || ""}>{item.requirement} · {item.status}</span>)
              : <span className="muted-copy">No assessed gaps detected.</span>}
          </div>
        </div>
        <div id="ats-eligibility-block" className="report-block" hidden={!eligibility.length}>
          <h3>Eligibility flags from the job description</h3>
          <BulletList id="ats-eligibility-flags" items={eligibility} />
        </div>
        <div className="report-block">
          <h3>Evidence-backed improvements</h3>
          <BulletList id="ats-match-suggestions" items={result?.suggestions?.length ? result.suggestions : ["Keep the resume evidence specific and truthful."]} />
        </div>
        <AiFeedback prefix="job-match" status={commentary.status} commentary={commentary.commentary} />
      </article>
    </DiagnosticSheet>
  );
}
