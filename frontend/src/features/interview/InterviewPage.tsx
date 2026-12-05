import { useEffect, useRef, useState } from "react";
import { CareerAction, CareerEditor, SecondaryAction } from "../../shared/career/CareerFields";
import { useActiveTab } from "../../shared/lib/navigation";
import { useStore } from "../../shared/lib/store";
import { showErrorToast } from "../../shared/ui/feedback";
import { revealField } from "../../shared/ui/fieldErrors";
import { Icon } from "../../shared/ui/Icon";
import { CandidateSource, useCandidateSource } from "../profile";
import { requireAiConfig } from "../settings";
import { analyzeAnswer, generateQuestions } from "./api";
import { CriteriaResults } from "./components/Criteria";
import { PracticeHistory, type PracticeHistoryHandle } from "./components/PracticeHistory";
import { emptyResponse, formatElapsed, performanceLabel, stepLabel, type Analysis, type Question, type Response } from "./model";
import { incomingJob } from "./store";
import { useRecorder } from "./useRecorder";

type ErrorKey = "jd" | "answer";

function focusQuestion() {
  requestAnimationFrame(() => document.getElementById("interview-q-text")?.focus());
}

function Report({ data }: { data: Analysis }) {
  const score = Number(data.score) || 0;
  const duration = Number(data.answer_duration_seconds) || 0;
  const criteria = data.criteria_results || [];
  const timeline = data.timeline || [];
  return (
    <>
      <h2 className="practice-report-title">Answer feedback</h2>
      <div className="score-card-header">
        <div className="report-score">
          <span className="score-number" id="interview-score-num">{score}</span>
          <span className="score-max">/100</span>
        </div>
        <div className="score-meta-text">
          <span className="score-level-pill" id="interview-level-pill">{performanceLabel(score)}</span>
          <p className="score-summary-text" id="interview-summary-text">{data.summary || ""}</p>
        </div>
      </div>
      <div id="star-feedback-block" className="report-block" hidden={!data.star_feedback}>
        <h4>STAR Method Evaluation</h4>
        <p id="star-feedback-text" className="detail-description">{data.star_feedback}</p>
      </div>
      <div id="criteria-results-block" className="report-block" hidden={!criteria.length}>
        <h4>Criteria Check</h4>
        <div id="interview-criteria-wrap" className="criteria-list"><CriteriaResults results={criteria} /></div>
      </div>
      <div id="transcript-block" className="report-block" hidden={!data.transcript}>
        <h4>Your Answer Transcript</h4>
        <p id="interview-transcript-text" className="detail-description">
          {data.transcript}
          {data.transcript_language ? ` (${data.transcript_language})` : ""}
          {duration ? ` — ${Math.round(duration)}s` : ""}
        </p>
      </div>
      <div className="report-block">
        <h4>Timeline Analysis</h4>
        <div id="interview-timeline-wrap" className="timeline-list">
          {timeline.length ? timeline.map((item, index) => (
            <div key={index} className="timeline-event-item">
              <span className="timeline-ts">{item.section || item.type || "Observation"}</span>
              <span className="timeline-obs">{item.observation}</span>
            </div>
          )) : <p className="detail-description">No specific answer-phase notes.</p>}
        </div>
      </div>
      <div className="report-block">
        <h4>Improvement Advice</h4>
        <ul id="interview-advice-wrap" className="career-bullet-list">
          {(data.advice || []).map((advice, index) => <li key={index}>{advice}</li>)}
        </ul>
      </div>
    </>
  );
}

export function InterviewPage() {
  const tab = useActiveTab();
  const incoming = useStore(incomingJob);
  const history = useRef<PracticeHistoryHandle>(null);
  const [jdText, setJdText] = useState("");
  const [setupOpen, setSetupOpen] = useState(true);
  const [errors, setErrors] = useState<Partial<Record<ErrorKey, string>>>({});
  const [questions, setQuestions] = useState<Question[]>([]);
  const [currentIndex, setCurrentIndex] = useState(0);
  const [responses, setResponsesState] = useState<Record<number, Response>>({});
  const [answered, setAnswered] = useState<Set<number>>(new Set());
  const [analyzing, setAnalyzing] = useState<Set<number>>(new Set());
  const [completed, setCompleted] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [advancing, setAdvancing] = useState(false);
  const [finishingRecording, setFinishingRecording] = useState(false);
  // Mirrors for async handlers that must see the latest values.
  const responsesRef = useRef(responses);
  const currentRef = useRef(currentIndex);
  currentRef.current = currentIndex;
  const sessionId = useRef<string | null>(null);
  const tabRef = useRef(tab);
  tabRef.current = tab;

  const source = useCandidateSource();

  function setError(key: ErrorKey, message: string | null) {
    setErrors((current) => {
      const next = { ...current };
      if (message) next[key] = message;
      else delete next[key];
      return next;
    });
  }

  function setResponses(next: Record<number, Response>) {
    responsesRef.current = next;
    setResponsesState(next);
  }

  function updateResponse(index: number, patch: Partial<Response>) {
    const current = responsesRef.current[index] ?? emptyResponse();
    setResponses({ ...responsesRef.current, [index]: { ...current, ...patch } });
  }

  const recorder = useRecorder((questionIndex, { blob, seconds }) => {
    updateResponse(questionIndex, { recordedBlob: blob, recordingDurationSeconds: seconds });
    const text = responsesRef.current[questionIndex]?.text || "";
    if (!blob && !text.trim() && currentRef.current === questionIndex && tabRef.current === "tab-interview") {
      setError("answer", "No audio was captured. Record again or type your answer.");
    }
  });

  useEffect(() => {
    if (!incoming) return;
    setJdText(incoming.job.jd);
    setError("jd", null);
    setSetupOpen(true);
    requestAnimationFrame(() => document.getElementById("interview-jd-text")?.focus());
  }, [incoming]);

  function resetSession() {
    sessionId.current = null;
    setQuestions([]);
    setCurrentIndex(0);
    setResponses({});
    setAnswered(new Set());
    setAnalyzing(new Set());
    setCompleted(false);
    setAdvancing(false);
  }

  function showQuestion(index: number) {
    setCurrentIndex(index);
    setError("answer", null);
  }

  async function generate() {
    const jd = jdText.trim();
    if (!jd || Array.from(jd).length > 20000) {
      setError("jd", jd ? "Shorten the job description to 20,000 characters or less." : "Paste the target job description.");
      revealField("interview-jd-text");
      return;
    }
    setError("jd", null);
    if (!source.readyForGeneration()) return;
    const resumeText = source.resumeText.trim();
    if (!resumeText) {
      source.showSourceError("Add resume information to Profile or choose Resume PDF.", "Upload a text-based resume PDF and wait for extraction.");
      return;
    }
    if (Array.from(resumeText).length > 30000) {
      source.showSourceError("Shorten your Profile resume to 30,000 characters or choose a shorter PDF.", "Choose a resume PDF with 30,000 characters or less.");
      return;
    }
    const config = requireAiConfig();
    if (!config) return;

    await recorder.stop();
    resetSession();
    setGenerating(true);
    let received: Question[] = [];
    try {
      await generateQuestions(jd, resumeText, config, (event) => {
        if (event.type === "question") {
          received = [...received, event.question];
          setQuestions(received);
          if (received.length === 1) {
            setSetupOpen(false);
            showQuestion(0);
            focusQuestion();
          }
        } else if (event.type === "error") {
          throw new Error(event.detail || "Question generation failed");
        } else if (event.type === "done") {
          const final = Array.isArray(event.questions) ? event.questions : [];
          if (!final.length) throw new Error("Model returned no questions");
          const first = !received.length;
          received = final;
          setQuestions(final);
          sessionId.current = event.session_id || null;
          setCurrentIndex((index) => Math.min(index, final.length - 1));
          if (first) {
            setSetupOpen(false);
            focusQuestion();
          }
        }
      });
      if (!received.length) throw new Error("Model returned no questions");
      if (sessionId.current) history.current?.refresh();
    } catch (error) {
      showErrorToast(error, { title: "Question generation failed" });
    } finally {
      setGenerating(false);
    }
  }

  async function startRecording() {
    const index = currentIndex;
    try {
      setCompleted(false);
      updateResponse(index, { recordedBlob: null, recordingDurationSeconds: 0 });
      setError("answer", null);
      await recorder.start(index);
    } catch (error) {
      const message = error instanceof Error && error.message ? error.message : "Microphone access failed.";
      showErrorToast(`${message} You can type your answer or allow microphone access and try again.`, { title: "Microphone unavailable" });
    }
  }

  async function analyze() {
    const jd = jdText.trim();
    const index = currentIndex;
    const question = questions[index];
    if (!jd) {
      setSetupOpen(true);
      setError("jd", "Paste the job description for this practice session.");
      revealField("interview-jd-text");
      return;
    }
    let blob = responsesRef.current[index]?.recordedBlob ?? null;
    if (recorder.recordingIndex === index) {
      setFinishingRecording(true);
      blob = await recorder.stop();
      setFinishingRecording(false);
    }
    const answerText = (responsesRef.current[index]?.text || "").trim();
    if (!answerText && !blob) {
      setError("answer", "Type your answer or record a response.");
      revealField("interview-answer-text");
      return;
    }
    const config = requireAiConfig();
    if (!config) return;

    const form = new FormData();
    form.append("job_description", jd);
    form.append("question_context", question?.question || "");
    form.append("answer_text", answerText);
    form.append("provider", config.provider || "");
    form.append("model_name", config.model_name || "");
    form.append("api_key", config.api_key || "");
    form.append("api_base", config.api_base || "");
    if (blob) form.append("audio_file", blob, `answer-${index + 1}.webm`);
    if (sessionId.current) {
      form.append("session_id", sessionId.current);
      form.append("question_index", String(index));
    }
    const criteria = question?.evaluation_criteria || question?.eval_criteria || [];
    if (criteria.length) form.append("evaluation_criteria", criteria.map((item) => `- ${item}`).join("\n"));

    setAnalyzing((current) => new Set(current).add(index));
    setCompleted(false);
    try {
      const data = await analyzeAnswer(form);
      updateResponse(index, { analysis: data, ...(!answerText && data.transcript ? { text: data.transcript } : {}) });
      setAnswered((current) => new Set(current).add(index));
      if (currentRef.current === index) {
        requestAnimationFrame(() => document.getElementById("btn-next-question")?.scrollIntoView({ block: "nearest" }));
      }
    } catch (error) {
      showErrorToast(error, { title: "Answer analysis failed" });
    } finally {
      setAnalyzing((current) => {
        const next = new Set(current);
        next.delete(index);
        return next;
      });
    }
  }

  async function next() {
    if (!questions.length) return;
    setAdvancing(true);
    try {
      await recorder.stop();
      if (currentIndex < questions.length - 1) {
        showQuestion(currentIndex + 1);
        focusQuestion();
      } else {
        setCompleted(true);
        history.current?.refresh();
      }
    } finally {
      setAdvancing(false);
    }
  }

  async function reset() {
    await recorder.release();
    source.resetToProfile();
    setErrors({});
    setJdText("");
    setSetupOpen(true);
    resetSession();
  }

  const question = questions[currentIndex];
  const response = responses[currentIndex] ?? emptyResponse();
  const recordingHere = recorder.recordingIndex !== null && recorder.recordingIndex === currentIndex;
  const isAnalyzing = analyzing.has(currentIndex);
  const last = currentIndex === questions.length - 1;
  const done = last && completed;
  const status = recordingHere ? "Recording — click Analyze when you finish." : response.recordedBlob ? "Recording saved for this question." : "";
  const analyzeLabel = finishingRecording ? "Finishing recording…" : isAnalyzing ? "Analyzing…" : recordingHere ? "Stop & analyze" : "Analyze answer";

  return (
    <section className="practice-studio" aria-label="Interview practice">
      <header className="practice-heading">
        <h1>Interview practice</h1>
        <SecondaryAction id="interview-jump-history" label="History" icon="history" onClick={() => history.current?.focus()} />
      </header>
      <div className="studio-session">
        <div className="studio-desk">
          <details id="interview-setup" className="studio-setup" open={setupOpen} onToggle={(event) => setSetupOpen(event.currentTarget.open)}>
            <summary>
              Session brief
              <Icon name="chevron-right" />
            </summary>
            <div className="interview-setup-fields">
              <div className="field-group">
                <label className="field-label" htmlFor="interview-jd-text">Target job description</label>
                <CareerEditor id="interview-jd-text" className="career-textarea" rows={5} value={jdText} error={errors.jd}
                  placeholder="Paste the job description or start a practice session from a job posting…"
                  onChange={(value) => { setJdText(value); setError("jd", null); }} />
              </div>
              <CandidateSource prefix="int" source={source} />
              <div className="practice-start-actions">
                <SecondaryAction id="clear-interview" label="Reset" icon="refresh" onClick={() => void reset()} />
                <CareerAction action="generate-questions" disabled={generating} onClick={() => void generate()} />
              </div>
            </div>
          </details>
          <div id="interview-loading" className="loading-state" role="status" hidden={!(generating && !questions.length)}>
            <div className="spinner" />
            <span id="interview-loading-text">Generating tailored interview questions…</span>
          </div>

          <div id="interview-active-card" className="career-card" hidden={!question}>
            <div className="interview-stepper" id="interview-stepper" role="group" aria-label="Interview questions">
              {questions.map((item, index) => {
                const isDone = answered.has(index);
                const state = index === currentIndex ? " active" : isDone ? " done" : "";
                return (
                  <button key={index} className={`step-badge control-glass${state}`} type="button" title={item.question}
                    aria-label={`Question ${index + 1}, ${stepLabel(item, index)}${isDone ? ", answered" : ""}`}
                    aria-current={index === currentIndex ? "step" : "false"}
                    onClick={async () => { await recorder.stop(); showQuestion(index); focusQuestion(); }}>
                    {isDone ? "✓" : index + 1}
                  </button>
                );
              })}
            </div>
            <div className="question-prompt-box">
              <div className="question-badge" id="interview-q-category">
                {question ? `Question ${currentIndex + 1} of 7 · ${stepLabel(question, currentIndex)}` : "Question 1"}
              </div>
              <h3 id="interview-q-text" tabIndex={-1}>{question?.question ?? ""}</h3>
            </div>
            <div className="answer-block">
              <div className="answer-block-head">
                <label className="field-label" htmlFor="interview-answer-text">Your response</label>
                <div className="recording-inline">
                  <span className="recording-timer" id="recording-timer" hidden={!recordingHere}>
                    <span className="rec-dot" />
                    <span id="recording-time-text">{formatElapsed(recorder.seconds)}</span>
                  </span>
                  <span id="recording-inline-status" className="recording-inline-status" role="status" hidden={!status}>{status}</span>
                </div>
              </div>
              <CareerEditor id="interview-answer-text" className="career-textarea" rows={5} value={response.text} error={errors.answer}
                placeholder="Speak your answer, or type it here…"
                onChange={(value) => { updateResponse(currentIndex, { text: value }); setCompleted(false); setError("answer", null); }} />
              <div className="answer-actions">
                <CareerAction action="start-record" hidden={recordingHere} disabled={isAnalyzing} onClick={() => void startRecording()}>
                  {response.recordedBlob ? "Re-record" : "Start recording"}
                </CareerAction>
                <CareerAction action="stop-record" hidden={!recordingHere} onClick={() => void recorder.stop()} />
                <CareerAction action="analyze-answer" disabled={isAnalyzing || finishingRecording} onClick={() => void analyze()}>
                  {analyzeLabel}
                </CareerAction>
              </div>
            </div>
          </div>

          <div id="interview-report-card" className="career-card" hidden={!question || !response.analysis}>
            {response.analysis && <Report data={response.analysis} />}
            <div className="interview-next-actions">
              <CareerAction action="next-question" feedback={done ? "success" : undefined}
                disabled={done || generating || advancing || analyzing.size > 0} onClick={() => void next()}>
                <span aria-live="polite">{done ? "Completed" : last ? "Finish" : "Next question"}</span>
              </CareerAction>
              <p id="interview-completion-status" className="inline-save-status" role="status" aria-atomic="true">
                {completed ? "Practice complete. Review your feedback or start a new interview." : ""}
              </p>
            </div>
          </div>
        </div>
        <aside id="interview-empty" className="practice-outline" aria-labelledby="practice-outline-title"
          hidden={generating || questions.length > 0}>
          <h2 id="practice-outline-title">Session outline</h2>
          <ol>
            <li><span>Q1</span><div><strong>Introduction</strong><p>Introduce yourself in the context of the role.</p></div></li>
            <li><span>Q2–4</span><div><strong>Work experience</strong><p>Discuss a recent role and technical follow-ups.</p></div></li>
            <li><span>Q5–7</span><div><strong>Projects</strong><p>Explain design decisions, trade-offs and scale.</p></div></li>
          </ol>
        </aside>
      </div>
      <PracticeHistory ref={history} onDeleted={(id) => { if (sessionId.current === id) sessionId.current = null; }} />
    </section>
  );
}
