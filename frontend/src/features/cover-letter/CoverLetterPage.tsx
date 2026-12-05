import { useEffect, useRef, useState } from "react";
import { CareerAction, CareerEditor, CareerField, SecondaryAction } from "../../shared/career/CareerFields";
import { useActionFeedback } from "../../shared/hooks/useActionFeedback";
import { resumeContactUrl } from "../../shared/lib/format";
import { useActiveTab } from "../../shared/lib/navigation";
import { useStore } from "../../shared/lib/store";
import { showErrorToast, showToast } from "../../shared/ui/feedback";
import { revealField } from "../../shared/ui/fieldErrors";
import { Icon } from "../../shared/ui/Icon";
import { CandidateSource, useCandidateSource, type ProfileContext } from "../profile";
import { requireAiConfig } from "../settings";
import { exportLetter, generateLetter, type Contact, type LetterResult } from "./api";
import { incomingJob } from "./store";

const CONTACT_FIELDS = [
  ["full_name", "cl-full-name", "full name", "Full Name", "text", "e.g. Alex Chen"],
  ["email", "cl-email", "email address", "Email", "email", "e.g. alex@example.com"],
  ["phone", "cl-phone", "phone number", "Phone", "text", "e.g. +1 (555) 019-2834"],
  ["linkedin", "cl-linkedin", "LinkedIn or portfolio", "LinkedIn / Portfolio", "text", "e.g. linkedin.com/in/alex"],
] as const;
type ContactKey = (typeof CONTACT_FIELDS)[number][0];

const ROLE_FIELDS = [
  ["jobTitle", "cl-job-title", "Job Title", "e.g. Software Engineering Intern"],
  ["companyName", "cl-company-name", "Company Name", "e.g. Datadog"],
  ["companyLocation", "cl-company-location", "Company Location", "e.g. Toronto, ON"],
  ["hiringManager", "cl-hiring-manager", "Hiring Manager / Team", "e.g. Engineering Team"],
] as const;
type RoleKey = (typeof ROLE_FIELDS)[number][0];

const PROGRESS = [
  "Writer AI is drafting your cover letter…",
  "Reviewer AI is checking every factual claim…",
  "If rejected, Writer AI is revising the draft (up to 5 attempts)…",
];
const STAGE_LABELS: Record<string, string> = {
  writer: "Writer AI is drafting your cover letter…",
  writer_done: "Draft complete — Reviewer AI is checking every factual claim…",
  reviewer: "Reviewer AI is auditing factual grounding…",
};

type Profile = { basics?: Record<string, string | undefined> };
const emptyContact: Record<ContactKey, string> = { full_name: "", email: "", phone: "", linkedin: "" };
const emptyRole: Record<RoleKey, string> = { jobTitle: "", companyName: "", companyLocation: "", hiringManager: "" };

function profileContact(profile: Profile | null): Contact {
  const basics = profile?.basics || {};
  return {
    full_name: basics.full_name || "",
    email: basics.email || "",
    phone: basics.phone || "",
    linkedin: basics.linkedin_url || basics.github_url || basics.portfolio_url || "",
    address: [basics.city, basics.region, basics.country].filter(Boolean).join(", "),
  };
}

function ReviewCard({ result }: { result: LetterResult }) {
  const approved = result.review_approved === true;
  const rejected = result.review_approved === false;
  if (!approved && !rejected) return null;
  const attempts = result.review_attempts ? ` (${result.review_attempts}/5 attempts)` : "";
  const details = [...(result.review_unsupported_claims || []), ...(result.review_issues || [])];
  return (
    <section id="cl-review-card" className="cl-review-card" aria-label="Letter review">
      <h3>{approved ? `Reviewer approved the letter${attempts}` : `Reviewer requested revisions${attempts}`}</h3>
      <p>{result.review_summary || "Review the letter before sending."}</p>
      {details.length > 0 && <ul>{details.map((item, index) => <li key={index}>{item}</li>)}</ul>}
    </section>
  );
}

export function CoverLetterPage() {
  const tab = useActiveTab();
  const incoming = useStore(incomingJob);
  const profile = useRef<Profile | null>(null);
  const [contact, setContact] = useState(emptyContact);
  const [role, setRole] = useState(emptyRole);
  const [jobText, setJobText] = useState("");
  const [companyInfo, setCompanyInfo] = useState("");
  const [letter, setLetter] = useState("");
  const [errors, setErrors] = useState<Partial<Record<ContactKey | "jd" | "letter", string>>>({});
  const [briefOpen, setBriefOpen] = useState(true);
  const [draftShown, setDraftShown] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [progress, setProgress] = useState(PROGRESS[0]);
  const [result, setResult] = useState<LetterResult | null>(null);
  const exportDocx = useActionFeedback("Word (.docx)", { pending: "Exporting…", success: "Download started", resetAfter: 2200 });
  const exportPdf = useActionFeedback("PDF (.pdf)", { pending: "Exporting…", success: "Download started", resetAfter: 2200 });

  const source = useCandidateSource<{ text: string; contact_information?: Partial<Contact> }>({
    onProfileLoaded: (context: ProfileContext) => { profile.current = (context.profile as Profile) ?? null; },
    onExtract: (data) => {
      const fallback = profileContact(profile.current);
      setContact(Object.fromEntries(CONTACT_FIELDS.map(([key]) => [key, data.contact_information?.[key] || fallback[key] || ""])) as Record<ContactKey, string>);
      clearErrors(...CONTACT_FIELDS.map(([key]) => key));
    },
    onResetPdf: () => {
      setContact(emptyContact);
      clearErrors(...CONTACT_FIELDS.map(([key]) => key));
    },
  });

  function clearErrors(...keys: (ContactKey | "jd" | "letter")[]) {
    setErrors((current) => {
      const next = { ...current };
      keys.forEach((key) => delete next[key]);
      return next;
    });
  }

  useEffect(() => {
    if (!incoming) return;
    const { job } = incoming;
    setJobText(job.jd);
    setRole((current) => ({ ...current, jobTitle: job.title || "", companyName: job.company || "", companyLocation: job.location || "" }));
    clearErrors("jd");
    setBriefOpen(true);
    requestAnimationFrame(() => document.getElementById("cl-jd-text")?.focus());
  }, [incoming]);

  // Rotate the progress line until the stream reports a real stage.
  useEffect(() => {
    if (!generating) return;
    let stage = 0;
    setProgress(PROGRESS[0]);
    const timer = setInterval(() => {
      stage = (stage + 1) % PROGRESS.length;
      setProgress(PROGRESS[stage]);
    }, 2200);
    return () => clearInterval(timer);
  }, [generating]);

  function userInfo(): Contact {
    const info = profileContact(profile.current);
    if (source.isPdf) for (const [key] of CONTACT_FIELDS) info[key] = contact[key].trim();
    return info;
  }

  function validate(): boolean {
    if (!jobText.trim()) {
      setErrors({ jd: "Paste the target job description." });
      revealField("cl-jd-text");
      return false;
    }
    clearErrors("jd");
    if (!source.readyForGeneration()) return false;
    if (!source.resumeText.trim()) {
      source.showSourceError("Add resume information to Profile or choose Resume PDF.", "Upload a text-based resume PDF and wait for extraction.");
      return false;
    }
    const info = userInfo();
    if (!source.isPdf) {
      const missing = CONTACT_FIELDS.filter(([key]) => !info[key]).map(([, , label]) => label);
      if (missing.length) {
        source.showSourceError(`Add ${missing.join(", ")} to Profile or choose Resume PDF.`);
        return false;
      }
      return true;
    }
    const next: typeof errors = {};
    for (const [key, id, label] of CONTACT_FIELDS) {
      const input = document.getElementById(id) as HTMLInputElement | null;
      if (!info[key]) next[key] = `Enter your ${label}.`;
      else if (input?.validity.typeMismatch) next[key] = "Enter a valid email address.";
      else if (key === "linkedin" && !resumeContactUrl(info[key])) next[key] = "Enter a LinkedIn or portfolio link.";
    }
    setErrors(next);
    const first = CONTACT_FIELDS.find(([key]) => next[key]);
    if (first) revealField(first[1]);
    return !first;
  }

  async function generate() {
    if (!validate()) return;
    const config = requireAiConfig();
    if (!config) return;
    setBriefOpen(false);
    setDraftShown(true);
    setGenerating(true);
    setResult(null);
    try {
      const data = await generateLetter({
        resume_text: source.resumeText.trim(),
        job_description: jobText.trim(),
        provider: config.provider,
        model_name: config.model_name,
        api_key: config.api_key,
        api_base: config.api_base || "",
        date_str: new Intl.DateTimeFormat("en-CA", { year: "numeric", month: "long", day: "numeric" }).format(new Date()),
        user_info: userInfo(),
        job_title: role.jobTitle.trim(),
        company_name: role.companyName.trim(),
        company_location: role.companyLocation.trim(),
        hiring_manager: role.hiringManager.trim(),
        company_information: companyInfo.trim(),
      }, (stage, attempt) => {
        if (STAGE_LABELS[stage]) setProgress(`${STAGE_LABELS[stage]}${attempt ? ` (attempt ${attempt}/5)` : ""}`);
      });
      setLetter(data.text);
      setResult(data);
      if (data.review_approved !== true && data.review_approved !== false) {
        showToast(data.review_summary || "The draft is ready. The reviewer could not complete its check.", { variant: "info" });
      }
      if (tab === "tab-cover-letter") requestAnimationFrame(() => document.getElementById("cl-editor-text")?.focus());
    } catch (error) {
      setBriefOpen(true);
      setDraftShown(false);
      showErrorToast(error, { title: "Cover letter generation failed" });
    } finally {
      setGenerating(false);
    }
  }

  async function download(format: "docx" | "pdf") {
    const body = letter.trim();
    if (!body) {
      setErrors((current) => ({ ...current, letter: "Add letter text before exporting." }));
      revealField("cl-editor-text");
      return;
    }
    const feedback = format === "docx" ? exportDocx : exportPdf;
    await feedback.run(async () => {
      try {
        const blob = await exportLetter(body, userInfo(), format);
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = `Cover_Letter.${format}`;
        document.body.appendChild(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(url);
        return true;
      } catch (error) {
        showErrorToast(error, { title: "Export failed" });
        return false;
      }
    });
  }

  function reset() {
    source.resetToProfile();
    setErrors({});
    setJobText("");
    setLetter("");
    setResult(null);
    setRole(emptyRole);
    setCompanyInfo("");
    setBriefOpen(true);
    setDraftShown(false);
  }

  return (
    <section className="letter-workspace career-workspace">
      <header className="letter-heading">
        <h1>Cover Letter</h1>
        <div className="workspace-actions">
          <SecondaryAction id="clear-cover-letter" label="Reset" icon="refresh" disabled={generating} onClick={reset} />
          <CareerAction action="generate-cl" disabled={generating} onClick={() => void generate()} />
        </div>
      </header>
      <details id="cl-brief" className="letter-brief" open={briefOpen} onToggle={(event) => setBriefOpen(event.currentTarget.open)}>
        <summary>
          <Icon name="document" />
          Letter brief
          <Icon name="chevron-down" />
        </summary>
        <div className="letter-intake">
          <aside className="letter-source" aria-label="Candidate information">
            <CandidateSource prefix="cl" source={source} pdfOnly={
              <div id="cl-contact-section" className="cl-contact-section">
                <span className="field-label">Contact Details</span>
                <div className="career-config-grid">
                  {CONTACT_FIELDS.map(([key, id, , label, type, placeholder]) => (
                    <div key={key}>
                      <label className="subfield-label" htmlFor={id}>{label}</label>
                      <CareerField type={type} id={id} placeholder={placeholder} value={contact[key]} error={errors[key]}
                        onChange={(value) => { setContact((current) => ({ ...current, [key]: value })); clearErrors(key); }} />
                    </div>
                  ))}
                </div>
              </div>
            } />
          </aside>
          <div className="letter-role">
            <div className="field-group">
              <label className="field-label" htmlFor="cl-jd-text">Target job description *</label>
              <CareerEditor id="cl-jd-text" className="career-textarea" rows={6} placeholder="Paste the target job description and requirements here…"
                value={jobText} error={errors.jd} onChange={(value) => { setJobText(value); clearErrors("jd"); }} />
            </div>
            <details className="cl-additional-section">
              <summary>Additional job details</summary>
              <div className="career-config-grid">
                {ROLE_FIELDS.map(([key, id, label, placeholder]) => (
                  <div key={key}>
                    <label className="field-label" htmlFor={id}>{label}</label>
                    <CareerField type="text" id={id} placeholder={placeholder} value={role[key]}
                      onChange={(value) => setRole((current) => ({ ...current, [key]: value }))} />
                  </div>
                ))}
              </div>
              <label className="field-label" htmlFor="cl-company-info">Company Information</label>
              <CareerEditor id="cl-company-info" className="career-textarea" rows={3} placeholder="Product, mission, or team details…"
                value={companyInfo} onChange={setCompanyInfo} />
            </details>
          </div>
        </div>
      </details>
      <section id="cl-draft" className="letter-draft" aria-labelledby="cl-draft-title" hidden={!draftShown}>
        <div className="letter-draft-tools">
          <h2 id="cl-draft-title">Letter draft</h2>
          <div id="cl-export-group" className="export-btn-group" hidden={generating || !result}>
            <CareerAction action="export-docx" disabled={exportDocx.buttonProps.disabled} onClick={() => void download("docx")}>{exportDocx.text}</CareerAction>
            <CareerAction action="export-pdf" disabled={exportPdf.buttonProps.disabled} onClick={() => void download("pdf")}>{exportPdf.text}</CareerAction>
          </div>
        </div>
        <div id="cl-loading" className="loading-state" role="status" hidden={!generating}>
          <div className="spinner" />
          <span id="cl-loading-message">{progress}</span>
        </div>
        <div id="cl-result-card" className="career-card" hidden={generating || !result}>
          {result && <ReviewCard result={result} />}
          <label className="field-label" htmlFor="cl-editor-text">Letter text</label>
          <CareerEditor id="cl-editor-text" className="career-textarea cl-editor" rows={18} value={letter} error={errors.letter}
            onChange={(value) => { setLetter(value); clearErrors("letter"); exportDocx.reset(); exportPdf.reset(); }} />
        </div>
      </section>
    </section>
  );
}
