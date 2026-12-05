// Fields of an application record, shared by the detail pane and the Add form.
import { GlassCard, GlassInput } from "@zakisheriff/liquid-glass";
import { useId, useLayoutEffect, useRef, type ReactNode } from "react";
import { FieldNote } from "../../../shared/career/CareerFields";
import { handleGlassMenuKey } from "../../../shared/ui/glass-menu-keyboard";
import { Icon } from "../../../shared/ui/Icon";
import { SelectMenu, type Choice } from "../../../shared/ui/SelectMenu";
import { useContract } from "../contract";
import { ALL_WORK_MODES, WORK_MODES, type RecordField, type RecordValues } from "../model";

export type Mode = "drawer" | "custom";

/** Keep the library's live menu in the top layer, so scrolling panes and the Add popover cannot clip it. */
function useTopLayerMenu() {
  const host = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const root = host.current!;
    let surface: HTMLElement | null = null;
    function place() {
      if (!surface) return;
      const anchor = root.querySelector<HTMLButtonElement>('button[aria-haspopup="menu"]');
      if (!anchor) return;
      const rect = anchor.getBoundingClientRect();
      const left = Math.max(8, Math.min(rect.left, innerWidth - surface.offsetWidth - 8));
      const top = rect.top + surface.offsetHeight <= innerHeight - 8 ? rect.top : Math.max(8, rect.bottom - surface.offsetHeight);
      surface.style.left = left + "px";
      surface.style.top = top + "px";
    }
    function stopPositioning() {
      window.removeEventListener("resize", place);
      document.removeEventListener("scroll", place, true);
    }
    const observer = new MutationObserver(() => {
      const next = root.querySelector<HTMLElement>(".lg-menu-surface");
      if (next === surface) return;
      stopPositioning();
      surface = next;
      if (!surface) return;
      surface.popover = "manual";
      surface.showPopover();
      place();
      window.addEventListener("resize", place);
      document.addEventListener("scroll", place, true);
    });
    observer.observe(root, { childList: true, subtree: true });
    return () => {
      observer.disconnect();
      stopPositioning();
    };
  }, []);
  return host;
}

export function ApplicationChoice({ id, label, choices, value, onChange, stage = false, compact = false, disabled = false, hideChoice }: {
  id: string; label: string; choices: Choice[]; value: string; onChange: (value: string) => void;
  stage?: boolean; compact?: boolean; disabled?: boolean; hideChoice?: (choice: Choice) => boolean;
}) {
  const host = useTopLayerMenu();
  return (
    <div ref={host} id={id} className={"record-field record-choice-field" + (compact ? " record-choice-compact" : "")}
      data-stage={stage ? value : undefined} onKeyDown={handleGlassMenuKey}>
      {!compact && <span className="field-label">{label}</span>}
      <SelectMenu label={label} choices={choices} value={value} onChange={onChange} disabled={disabled}
        leading={stage && <i aria-hidden="true" />} className="record-choice-menu" lockedClassName="record-locked-choice" hideChoice={hideChoice} />
    </div>
  );
}

type FieldProps = {
  values: RecordValues;
  errors: Partial<Record<RecordField, string>>;
  onChange: (field: RecordField, value: string) => void;
};

function RecordText({ id, field, label, placeholder, autoFocus, wide, labelledOutside, type = "text", disabled, values, errors, onChange }: FieldProps & {
  id: string; field: RecordField; label: string; placeholder?: string; autoFocus?: boolean; wide?: boolean;
  labelledOutside?: boolean; type?: "text" | "url"; disabled?: boolean;
}) {
  const noteId = useId();
  const error = errors[field];
  return (
    <div className={"record-field" + (wide ? " record-wide" : "")}>
      <GlassInput id={id} type={type} label={labelledOutside ? undefined : label} aria-label={label}
        className={error ? "record-glass-input has-field-error" : "record-glass-input"} autoFocus={autoFocus} autoComplete="off"
        placeholder={placeholder} disabled={disabled} value={values[field]}
        {...(error ? { "aria-invalid": true, "aria-describedby": noteId } : {})}
        onChange={(event) => onChange(field, event.currentTarget.value)} />
      <FieldNote id={noteId} message={error} />
    </div>
  );
}

function DateField({ id, field, label, disabled, values, onChange }: FieldProps & { id: string; field: RecordField; label: string; disabled?: boolean }) {
  return (
    <div className="record-field">
      <label className="field-label" htmlFor={id}>{label}</label>
      <input className="career-input" id={id} type="date" disabled={disabled} value={values[field]}
        onChange={(event) => onChange(field, event.currentTarget.value)} />
    </div>
  );
}

export function ProgressFields({ mode, externalStatus, ...props }: FieldProps & { mode: Mode; externalStatus?: string | null }) {
  const { stages } = useContract();
  return (
    <GlassCard className="record-progress" role="group" aria-label="Application progress" radius="16px" padding="15px 16px" variant="clear">
      <h3>Application progress</h3>
      <div className="record-field-grid">
        <ApplicationChoice id={`${mode}-stage`} label="Stage" choices={stages} value={props.values.stage} stage
          onChange={(value) => props.onChange("stage", value)} />
        <DateField id={`${mode}-applied-at`} field="appliedAt" label="Applied date" {...props} />
        {mode === "drawer" && (
          <div id="drawer-external-status-group" className="record-wide record-external" hidden={!externalStatus}>
            <span>WaterlooWorks status</span><strong id="drawer-external-status">{externalStatus}</strong>
          </div>
        )}
      </div>
    </GlassCard>
  );
}

export function JobFields({ mode, locked = false, notice, ...props }: FieldProps & { mode: Mode; locked?: boolean; notice?: string }) {
  const edit = mode === "drawer";
  return (
    <section className="record-role">
      <h3>Position</h3>
      {edit && <p id="drawer-origin-notice" className="record-origin" hidden={!notice}>{notice}</p>}
      <div className="record-field-grid job-content-field">
        <RecordText id={edit ? "drawer-company-input" : "custom-company"} field="company" label="Company" autoFocus={!edit}
          placeholder="Company name" disabled={locked} {...props} />
        <RecordText id={edit ? "drawer-title-input" : "custom-title"} field="title" label="Job title" placeholder="Job title or role"
          disabled={locked} {...props} />
        <RecordText id={`${mode}-location`} field="location" label="Location" placeholder="City, region or remote" disabled={locked} {...props} />
        <ApplicationChoice id={`${mode}-work-mode`} label="Work mode" choices={edit ? ALL_WORK_MODES : WORK_MODES}
          value={props.values.workMode} disabled={locked} onChange={(value) => props.onChange("workMode", value)} />
      </div>
    </section>
  );
}

export function PostingFields({ mode, locked = false, open, onToggle, linkActions, readonlyDescription, ...props }: FieldProps & {
  mode: Mode; locked?: boolean; open: boolean; onToggle: (open: boolean) => void;
  /** Copy and Open buttons beside the drawer's link. */
  linkActions?: ReactNode;
  /** Rendered job description for read-only records. */
  readonlyDescription?: ReactNode;
}) {
  const { sources } = useContract();
  const edit = mode === "drawer";
  return (
    <details className="record-posting" open={open} onToggle={(event) => onToggle(event.currentTarget.open)}>
      <summary><Icon name="document" />Posting details<Icon name="chevron-down" /></summary>
      <div className="record-field-grid job-content-field">
        <ApplicationChoice id={`${mode}-source`} label="Source" choices={sources} value={props.values.source} disabled={locked}
          onChange={(value) => props.onChange("source", value)} />
        <DateField id={`${mode}-deadline`} field="deadline" label="Application deadline" disabled={locked} {...props} />
        <RecordText id={`${mode}-salary`} field="salary" label="Salary / pay rate" wide disabled={locked} {...props} />
        {edit ? (
          <div className="field-group job-content-field tracker-link-field">
            <label className="field-label" htmlFor="drawer-url">Posting link</label>
            <div className="tracker-link-row" data-field-control="">
              <RecordText id="drawer-url" field="url" label="Posting link" type="url" placeholder="https://" labelledOutside disabled={locked} {...props} />
              {linkActions}
            </div>
          </div>
        ) : (
          <RecordText id="custom-url" field="url" label="Posting link" type="url" placeholder="https://" wide {...props} />
        )}
        <div className="record-field record-wide">
          <label className="field-label" htmlFor={edit ? "drawer-jd-input" : "custom-job-description"}>Job description</label>
          {readonlyDescription}
          {!readonlyDescription && (
            <textarea id={edit ? "drawer-jd-input" : "custom-job-description"} className="career-textarea" rows={4}
              placeholder="Paste the job description…" disabled={locked} value={props.values.description}
              onChange={(event) => props.onChange("description", event.currentTarget.value)} />
          )}
        </div>
      </div>
    </details>
  );
}
