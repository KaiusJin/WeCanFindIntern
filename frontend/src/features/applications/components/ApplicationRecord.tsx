// The open application: progress, job details and its activity history.
import { GlassButton, GlassSegmented } from "@zakisheriff/liquid-glass";
import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";
import { useActionFeedback } from "../../../shared/hooks/useActionFeedback";
import { errorMessage } from "../../../shared/lib/http";
import { renderMarkdown } from "../../../shared/lib/markdown";
import { announceStatus, confirmDecision, showToast } from "../../../shared/ui/feedback";
import { Icon } from "../../../shared/ui/Icon";
import { deleteApplication, loadEvents, updateApplication } from "../api";
import {
  dateIso, isApplicationLink, jobPayload, recordErrors, recordValues, toDateInput, trackerDate,
  type Application, type ApplicationEvent, type RecordField, type RecordValues,
} from "../model";
import { JobFields, PostingFields, ProgressFields } from "./RecordFields";

const sections = [
  { label: "Details", icon: <Icon name="pen" /> },
  { label: "Activity", icon: <Icon name="history" /> },
];

export type ApplicationRecordHandle = {
  /** The list changed this record's progress; show it and reload the activity. */
  progressChanged(changes: { stage?: string; applied_at?: string | null }): void;
};

type Props = {
  app: Application;
  onClose: () => void;
  onSaved: () => Promise<void>;
  onDeleted: () => Promise<void>;
};

async function copyText(text: string): Promise<boolean> {
  try {
    if (!navigator.clipboard?.writeText) throw new Error("Clipboard API unavailable");
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const fallback = document.createElement("textarea");
    fallback.value = text;
    fallback.style.position = "fixed";
    fallback.style.opacity = "0";
    document.body.appendChild(fallback);
    try {
      fallback.select();
      return document.execCommand("copy");
    } catch {
      return false;
    } finally {
      fallback.remove();
    }
  }
}

function Timeline({ events }: { events: ApplicationEvent[] | null }) {
  if (events === null) return <p className="tracker-view-status">Loading progress…</p>;
  if (!events.length) return <p className="tracker-view-status">No progress recorded yet.</p>;
  return events.map((event, index) => {
    const stageKey = (event.title || "").toLowerCase().replace(/[^a-z]/g, "");
    return (
      <article key={index} className="timeline-item">
        <div className="timeline-spine">
          <span className={`timeline-marker event-${event.event_type || "stage_change"} stage-${stageKey}`} />
        </div>
        <div className="timeline-content">
          <div className="timeline-header">
            <strong className="timeline-title">{event.title}</strong>
            <time className="timeline-time">{trackerDate(event.occurred_at)}</time>
          </div>
          {event.details && <p>{event.details}</p>}
        </div>
      </article>
    );
  });
}

export const ApplicationRecord = forwardRef<ApplicationRecordHandle, Props>(function ApplicationRecord({ app, onClose, onSaved, onDeleted }, ref) {
  const [values, setValues] = useState<RecordValues>(() => recordValues(app));
  const [heading, setHeading] = useState(app);
  const [errors, setErrors] = useState<Partial<Record<RecordField, string>>>({});
  const [section, setSection] = useState(0);
  const [postingOpen, setPostingOpen] = useState(false);
  const [events, setEvents] = useState<ApplicationEvent[] | null>(null);
  const [saving, setSaving] = useState(false);
  const body = useRef<HTMLDivElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const currentId = useRef(app.id);
  const save = useActionFeedback("Save changes");
  const copy = useActionFeedback("Copy", { pending: "Copying…", success: "Copied", resetAfter: 1800 });

  const readonly = app.origin_type === "platform_bookmark";
  const waterloo = app.source === "waterloo_work";

  const reloadTimeline = useCallback(async (id: string) => {
    setEvents(null);
    try {
      const loaded = await loadEvents(id);
      if (currentId.current === id) setEvents(loaded);
    } catch (error) {
      if (currentId.current !== id) return;
      setEvents([]);
      showToast(errorMessage(error, "Could not load application progress."), { variant: "error" });
    }
  }, []);

  // A different application was opened.
  useEffect(() => {
    currentId.current = app.id;
    setValues(recordValues(app));
    setHeading(app);
    setErrors({});
    setSection(0);
    setPostingOpen(false);
    save.reset();
    copy.reset();
    if (body.current) body.current.scrollTop = 0;
    closeButton.current?.focus({ preventScroll: true });
    void reloadTimeline(app.id);
  }, [app.id]);

  useImperativeHandle(ref, () => ({
    progressChanged(changes) {
      setValues((current) => ({
        ...current,
        ...("stage" in changes && changes.stage ? { stage: changes.stage } : {}),
        ...("applied_at" in changes ? { appliedAt: toDateInput(changes.applied_at) } : {}),
      }));
      if (changes.stage) setHeading((current) => ({ ...current, stage: changes.stage! }));
      void reloadTimeline(currentId.current);
    },
  }), [reloadTimeline]);

  function change(field: RecordField, value: string) {
    setValues((current) => ({ ...current, [field]: value }));
    if (errors[field]) setErrors((current) => ({ ...current, [field]: undefined }));
    save.reset();
  }

  async function submit() {
    if (saving) return;
    const found = recordErrors(values, { jobFields: !readonly });
    setErrors(found);
    const first = Object.keys(found)[0] as RecordField | undefined;
    if (first) {
      const id = { company: "drawer-company-input", title: "drawer-title-input", url: "drawer-url" }[first as string];
      if (first === "url") setPostingOpen(true);
      if (id) requestAnimationFrame(() => document.getElementById(id)?.focus());
      return;
    }
    const id = app.id;
    const payload = {
      stage: values.stage,
      applied_at: dateIso(values.appliedAt),
      ...(app.origin_type === "custom" ? jobPayload(values) : {}),
    };
    setSaving(true);
    await save.run(async () => {
      try {
        const saved = await updateApplication(id, payload);
        if (currentId.current === id) setHeading(saved);
        return true;
      } catch (error) {
        showToast(errorMessage(error, "Could not save this application."), { variant: "error" });
        return false;
      }
    }).then(async (succeeded) => {
      if (!succeeded) return;
      await onSaved();
      if (currentId.current === id) await reloadTimeline(id);
    }).finally(() => setSaving(false));
  }

  async function remove() {
    const confirmed = await confirmDecision({
      title: "Delete application?",
      message: `“${heading.title}” and its activity will be permanently deleted.`,
      confirmLabel: "Delete application",
      destructive: true,
    });
    if (!confirmed) return;
    try {
      await deleteApplication(app.id);
    } catch (error) {
      showToast(errorMessage(error, "Could not delete this application."), { variant: "error" });
      return;
    }
    announceStatus("Application deleted.");
    await onDeleted();
  }

  async function copyLink() {
    const url = values.url.trim();
    if (!url) return;
    const copied = await copy.run(() => copyText(url));
    if (!copied) showToast("Could not copy the link. Select the URL and copy it manually.", { variant: "error" });
  }

  const url = values.url.trim();
  const validLink = isApplicationLink(url);
  return (
    <>
      <header className="record-heading">
        <div className="record-heading-text">
          <h2 id="drawer-title">{heading.title}</h2>
          <p><span id="drawer-company">{heading.company_name}</span><span id="drawer-location-label">{heading.location_text || ""}</span></p>
        </div>
        <GlassButton ref={closeButton} id="close-tracker-drawer" size="sm" icon={<Icon name="close" />} aria-label="Close application details" onClick={onClose} />
      </header>
      <div className="record-toolbar">
        <GlassSegmented className="record-sections" size="sm" aria-label="Application sections" options={sections}
          value={section} onChange={(index) => { setSection(index); if (body.current) body.current.scrollTop = 0; }} />
      </div>
      <div className="tracker-drawer-body record-body" ref={body}>
        <div role="tabpanel" aria-label="Details" hidden={section !== 0}>
          <ProgressFields mode="drawer" values={values} errors={errors} onChange={change} externalStatus={app.external_status} />
          <JobFields mode="drawer" values={values} errors={errors} onChange={change} locked={readonly}
            notice={readonly ? `Job details from ${waterloo ? "WaterlooWorks" : "WeCanFindIntern"} are read-only.` : undefined} />
          <PostingFields mode="drawer" values={values} errors={errors} onChange={change} locked={readonly}
            open={postingOpen} onToggle={setPostingOpen}
            readonlyDescription={readonly ? (
              <div id="drawer-jd-readonly" className="tracker-jd-copy"
                dangerouslySetInnerHTML={{ __html: app.job_description ? renderMarkdown(app.job_description) : "<p>No job description is available.</p>" }} />
            ) : undefined}
            linkActions={<>
              <GlassButton id="drawer-copy-job" size="sm" {...copy.buttonProps} disabled={!url || copy.buttonProps.disabled} onClick={() => void copyLink()}>
                {copy.text}
              </GlassButton>
              <GlassButton id="drawer-open-job" size="sm" href={validLink ? url : "#"} target="_blank" hidden={!validLink}
                icon={<Icon name="arrow-up-right" />}>Open</GlassButton>
            </>} />
        </div>
        <section className="record-activity" role="tabpanel" aria-label="Activity" hidden={section !== 1}>
          <h3>Activity history</h3>
          <div id="tracker-timeline" className="tracker-timeline"><Timeline events={events} /></div>
        </section>
      </div>
      <footer className="record-footer" hidden={section !== 0}>
        <GlassButton id="btn-delete-tracked-app" size="sm" variant="clear" tint="var(--danger)" destructive onClick={() => void remove()}>
          Delete application
        </GlassButton>
        <GlassButton id="save-tracker-drawer" size="sm" variant="tinted-filled" tint="var(--accent)" icon={<Icon name="check" />}
          {...save.buttonProps} disabled={saving || save.buttonProps.disabled} onClick={() => void submit()}>
          <span aria-live="polite">{save.text}</span>
        </GlassButton>
      </footer>
    </>
  );
});
