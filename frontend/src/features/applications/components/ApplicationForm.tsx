// Add an application that did not come from a job board.
import { GlassButton } from "@zakisheriff/liquid-glass";
import { useRef, useState, type FormEvent } from "react";
import { errorMessage } from "../../../shared/lib/http";
import { announceStatus, showToast } from "../../../shared/ui/feedback";
import { Icon } from "../../../shared/ui/Icon";
import { createApplication } from "../api";
import { dateIso, emptyRecord, jobPayload, recordErrors, type Application, type RecordField, type RecordValues } from "../model";
import { JobFields, PostingFields, ProgressFields } from "./RecordFields";

const FIELD_IDS: Partial<Record<RecordField, string>> = { company: "custom-company", title: "custom-title", url: "custom-url" };

export function ApplicationForm({ onCreated }: { onCreated: (app: Application) => Promise<void> }) {
  const popover = useRef<HTMLDivElement>(null);
  const [values, setValues] = useState<RecordValues>(emptyRecord);
  const [errors, setErrors] = useState<Partial<Record<RecordField, string>>>({});
  const [postingOpen, setPostingOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  function change(field: RecordField, value: string) {
    setValues((current) => ({ ...current, [field]: value }));
    if (errors[field]) setErrors((current) => ({ ...current, [field]: undefined }));
  }

  function reset() {
    setValues(emptyRecord());
    setErrors({});
    setPostingOpen(false);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (submitting) return;
    const found = recordErrors(values);
    setErrors(found);
    const first = Object.keys(found)[0] as RecordField | undefined;
    if (first) {
      if (first === "url") setPostingOpen(true);
      requestAnimationFrame(() => document.getElementById(FIELD_IDS[first]!)?.focus());
      return;
    }
    setSubmitting(true);
    try {
      const saved = await createApplication({ ...jobPayload(values), stage: values.stage, applied_at: dateIso(values.appliedAt) });
      popover.current?.hidePopover();
      reset();
      announceStatus("Application added.");
      await onCreated(saved);
    } catch (error) {
      showToast(errorMessage(error, "Could not add this application."), { variant: "error" });
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div id="custom-job-dialog" ref={popover} role="dialog" popover="auto" data-workspace-popover="tab-tracker"
      className="workspace-form-popover application-form" aria-labelledby="custom-job-heading">
      <header className="record-heading">
        <h2 id="custom-job-heading">Add application</h2>
        <GlassButton id="close-custom-job-dialog" size="sm" icon={<Icon name="close" />} aria-label="Close add application"
          popoverTarget="custom-job-dialog" popoverTargetAction="hide" />
      </header>
      <form id="custom-job-form" noValidate onSubmit={(event) => void submit(event)}>
        <div className="record-form-body">
          <JobFields mode="custom" values={values} errors={errors} onChange={change} />
          <ProgressFields mode="custom" values={values} errors={errors} onChange={change} />
          <PostingFields mode="custom" values={values} errors={errors} onChange={change} open={postingOpen} onToggle={setPostingOpen} />
        </div>
        <footer className="record-footer">
          <GlassButton id="btn-cancel-custom-job" popoverTarget="custom-job-dialog" popoverTargetAction="hide" size="sm" onClick={reset}>Cancel</GlassButton>
          <GlassButton type="submit" size="sm" variant="tinted-filled" tint="var(--accent)" icon={<Icon name="check" />} disabled={submitting}>
            Save application
          </GlassButton>
        </footer>
      </form>
    </div>
  );
}
