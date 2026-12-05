// Form pieces shared by the career tools (resume diagnostics, cover letter, interview).
import { GlassButton, GlassCard, GlassInput } from "@zakisheriff/liquid-glass";
import { useId, useState, type ReactNode, type TextareaHTMLAttributes } from "react";
import { Icon } from "../ui/Icon";

export function FieldNote({ id, message }: { id: string; message?: string | null }) {
  return message ? <p className="field-error-message" id={id}>{message}</p> : null;
}

function errorProps(noteId: string, error?: string | null) {
  return error ? { "aria-invalid": true as const, "aria-describedby": noteId } : {};
}

type EditorProps = Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, "onChange" | "value"> & {
  value: string;
  onChange: (value: string) => void;
  error?: string | null;
};

/** A multi-line field on glass. */
export function CareerEditor({ value, onChange, error, ...props }: EditorProps) {
  const noteId = useId();
  return (
    <div data-career-editor="">
      <GlassCard radius="17px" padding="0" intensity={3} className={error ? "writing-glass has-field-error" : "writing-glass"} data-field-control="">
        <textarea {...props} {...errorProps(noteId, error)} value={value} onChange={(event) => onChange(event.currentTarget.value)} />
      </GlassCard>
      <FieldNote id={noteId} message={error} />
    </div>
  );
}

/** A single-line field on glass. */
export function CareerField({ id, value, onChange, placeholder, type, error }: {
  id: string; value: string; onChange: (value: string) => void; placeholder?: string; type?: string; error?: string | null;
}) {
  const noteId = useId();
  return (
    <div data-career-field="">
      <GlassInput id={id} type={type} placeholder={placeholder} value={value} className={error ? "has-field-error" : undefined}
        {...errorProps(noteId, error)} onChange={(event) => onChange(event.currentTarget.value)} />
      <FieldNote id={noteId} message={error} />
    </div>
  );
}

export function SecondaryAction({ id, label, icon, hidden, disabled, onClick }: {
  id?: string; label: string; icon?: string; hidden?: boolean; disabled?: boolean; onClick?: () => void;
}) {
  return (
    <span data-career-secondary={icon ?? ""}>
      <GlassButton size="sm" type="button" id={id} hidden={hidden} disabled={disabled} icon={icon ? <Icon name={icon} /> : undefined} onClick={onClick}>
        {label}
      </GlassButton>
    </span>
  );
}

const actions = {
  "run-ats-score": { label: "Analyze resume", icon: "document", variant: "tinted-filled" },
  "run-ats-match": { label: "Compare with role", icon: "target", variant: "tinted-filled" },
  "generate-cl": { label: "Generate letter", icon: "pen", variant: "tinted-filled" },
  "export-docx": { label: "Word (.docx)", icon: "document", variant: "glass" },
  "export-pdf": { label: "PDF (.pdf)", icon: "document", variant: "glass" },
  "generate-questions": { label: "Generate interview", icon: "chat", variant: "tinted-filled" },
  "start-record": { label: "Start recording", icon: "mic", variant: "glass" },
  "stop-record": { label: "Stop recording", icon: "stop", variant: "tinted" },
  "analyze-answer": { label: "Analyze answer", icon: "sparkles", variant: "tinted-filled" },
  "next-question": { label: "Next question", icon: "chevron-right", variant: "tinted-filled" },
} as const;
export type CareerActionName = keyof typeof actions;

export function CareerAction({ action, onClick, disabled, hidden, feedback, children }: {
  action: CareerActionName; onClick?: () => void; disabled?: boolean; hidden?: boolean; feedback?: "success"; children?: ReactNode;
}) {
  const { label, icon, variant } = actions[action];
  return (
    <span data-career-action={action}>
      <GlassButton id={"btn-" + action} size="sm" icon={<Icon name={icon} />} variant={variant}
        tint={action === "stop-record" ? "var(--danger)" : "var(--accent)"} hidden={hidden} disabled={disabled} data-feedback={feedback} onClick={onClick}>
        {children ?? label}
      </GlassButton>
    </span>
  );
}

/** PDF picker with drag and drop. The parent owns the extraction state. */
export function ResumeDropzone({ prefix, inputId, label, error, hasFile, onFile, onRemove, inputRef }: {
  prefix: string;
  inputId: string;
  label: string;
  error?: string | null;
  hasFile: boolean;
  onFile: (file: File) => void;
  onRemove: () => void;
  inputRef?: React.Ref<HTMLInputElement>;
}) {
  const noteId = useId();
  const [dragging, setDragging] = useState(false);
  const classes = ["file-dropzone", dragging ? "dragover" : "", error ? "has-field-error" : ""].filter(Boolean).join(" ");
  return (
    <>
      <div data-career-drop={prefix}>
        <GlassCard radius="17px" padding="0" intensity={3} className={classes} data-field-control="" id={prefix + "-dropzone"}
          onDragEnter={(event) => { event.preventDefault(); setDragging(true); }}
          onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
          onDragLeave={(event) => { event.preventDefault(); setDragging(false); }}
          onDrop={(event) => {
            event.preventDefault();
            setDragging(false);
            const file = event.dataTransfer?.files?.[0];
            if (file) onFile(file);
          }}>
          <input ref={inputRef} type="file" aria-label="Choose resume PDF" id={inputId} accept="application/pdf,.pdf" className="file-input"
            {...errorProps(noteId, error)}
            onChange={(event) => {
              const file = event.currentTarget.files?.[0];
              if (file) onFile(file);
            }} />
          <div className="dropzone-content">
            <span className="dropzone-icon"><Icon name="upload" /></span>
            <span className="dropzone-text" id={prefix + "-file-label"} role="status">{label}</span>
          </div>
        </GlassCard>
        <FieldNote id={noteId} message={error} />
      </div>
      <SecondaryAction label="Remove PDF" hidden={!hasFile} onClick={onRemove} />
    </>
  );
}
