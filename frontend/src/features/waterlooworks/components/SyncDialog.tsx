// The popover that chooses what a WaterlooWorks sync brings in, with the latest run's summary.
import { GlassButton, GlassSwitch } from "@zakisheriff/liquid-glass";
import { forwardRef, useId } from "react";
import { FieldNote } from "../../../shared/career/CareerFields";
import { Icon } from "../../../shared/ui/Icon";
import { boardRows, isReady, statusView, type SyncStatus } from "../model";

export type SyncChoice = { jobs: boolean; submitted: boolean };

const CHOICES = {
  jobs: ["Job postings", "Import postings from the included WaterlooWorks boards."],
  submitted: ["Submitted applications", "Update your application records, statuses, and deadlines."],
} as const;

function ChoiceSwitch({ option, checked, onChange, error }: {
  option: keyof typeof CHOICES; checked: boolean; onChange: (checked: boolean) => void; error?: string;
}) {
  const id = `ww-sync-${option}`;
  const noteId = useId();
  const [title, description] = CHOICES[option];
  return (
    <div id={`ww-sync-choice-${option}`}>
      <div className="ww-sync-choice-heading" data-field-control="">
        <label htmlFor={id}>
          <strong id={`${id}-label`}>{title}</strong>
          <small id={`${id}-description`}>{description}</small>
        </label>
        <GlassSwitch id={id} checked={checked} onChange={onChange} tint="var(--accent)" aria-labelledby={`${id}-label`}
          aria-describedby={error ? `${id}-description ${noteId}` : `${id}-description`} {...(error ? { "aria-invalid": true } : {})} />
      </div>
      <FieldNote id={noteId} message={error} />
    </div>
  );
}

type Props = {
  status: SyncStatus | null;
  choice: SyncChoice;
  onChoiceChange: (choice: SyncChoice) => void;
  onStart: () => void;
};

export const SyncDialog = forwardRef<HTMLDivElement, Props>(function SyncDialog({ status, choice, onChoiceChange, onStart }, ref) {
  const view = status ? statusView(status) : null;
  const selected = choice.jobs || choice.submitted;
  const ready = status ? isReady(status) : false;
  return (
    <div ref={ref} role="dialog" popover="auto" data-workspace-popover="tab-waterlooworks" id="ww-sync-dialog"
      className="settings-dialog ww-sync-dialog workspace-form-popover" aria-labelledby="ww-sync-dialog-title">
      <div className="settings-dialog-header">
        <div className="settings-title-wrap">
          <div className="settings-icon-badge" aria-hidden="true"><Icon name="campus" /></div>
          <div>
            <h3 id="ww-sync-dialog-title">Sync WaterlooWorks</h3>
            <p className="settings-subtitle">Choose what to bring into WeCanFindIntern.</p>
          </div>
        </div>
        <GlassButton id="ww-close-sync-dialog" popoverTarget="ww-sync-dialog" popoverTargetAction="hide" className="dialog-close"
          type="button" size="sm" variant="clear" aria-label="Close" icon={<Icon name="close" />} />
      </div>
      <div className="settings-body ww-sync-dialog-body">
        <div className="ww-sync-choice">
          <ChoiceSwitch option="jobs" checked={choice.jobs} onChange={(jobs) => onChoiceChange({ ...choice, jobs })} />
          <div className={`ww-board-list${choice.jobs ? "" : " disabled"}`} aria-label="Included boards">
            <p className="eyebrow">Included boards</p>
            {boardRows(status).map((board) => (
              <div key={board.name} data-ww-board={board.name}>
                <strong>{board.label}</strong>
                <span className="ww-board-count">{board.count}</span>
                <em className={`ww-board-state ${board.state}`} aria-label={board.stateLabel}>{board.mark}</em>
              </div>
            ))}
          </div>
        </div>
        <div className="ww-sync-choice">
          <ChoiceSwitch option="submitted" checked={choice.submitted} onChange={(submitted) => onChoiceChange({ ...choice, submitted })}
            error={selected ? undefined : "Select at least one item to sync."} />
        </div>
        <section className="ww-run-summary" aria-labelledby="ww-run-summary-title">
          <div className="ww-run-summary-heading">
            <p id="ww-run-summary-title" className="eyebrow">Run summary</p>
            <div className="ww-update-times" aria-label="Latest updates">
              <span id="ww-tracker-updated-at" className="muted-copy">{view?.trackerUpdated ?? "Tracker not updated yet"}</span>
            </div>
          </div>
          <div className="ww-stat-grid">
            <div><span>Stored jobs</span><strong id="ww-unique-count">{view?.stored ?? "0"}</strong></div>
            <div><span>Latest import</span><strong id="ww-posting-processed-count">{view?.processed ?? "0"}</strong></div>
            <div><span>Applications</span><strong id="ww-application-count">{view?.applications ?? "0"}</strong></div>
            <div><span>Boards failed</span><strong id="ww-board-failed-count">{view?.failedBoards ?? "0"}</strong></div>
          </div>
          <p id="ww-status-message" className="muted-copy" aria-live="polite">{status?.message || ""}</p>
        </section>
      </div>
      <footer className="settings-dialog-footer">
        <div id="ww-sync-actions" className="settings-footer-actions">
          <GlassButton id="ww-cancel-sync" popoverTarget="ww-sync-dialog" popoverTargetAction="hide" size="sm" type="button">Cancel</GlassButton>
          <GlassButton id="ww-start-sync" variant="filled" size="sm" type="button" disabled={!selected || !ready} onClick={onStart}>Start sync</GlassButton>
        </div>
      </footer>
    </div>
  );
});
