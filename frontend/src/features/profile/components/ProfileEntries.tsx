// The repeating chapters of the Profile: education, experience, projects and so on.
import { GlassButton, GlassInput } from "@zakisheriff/liquid-glass";
import { useId } from "react";
import { FieldNote } from "../../../shared/career/CareerFields";
import { handleGlassMenuKey } from "../../../shared/ui/glass-menu-keyboard";
import { Icon } from "../../../shared/ui/Icon";
import { SelectMenu } from "../../../shared/ui/SelectMenu";
import { entryPath, type DraftEntry, type FieldPath, type FieldType, type Section } from "../model";
import type { ProfileController } from "../useProfileEditor";

const LEVELS = ["Beginner", "Intermediate", "Advanced", "Fluent", "Native"];

type FieldProps = {
  name: string; label: string; type: FieldType; value: string; error?: string;
  onChange: (value: string) => void; onCommit: () => void;
};

function EntryField({ name, label, type, value, error, onChange, onCommit }: FieldProps) {
  const noteId = useId();
  const invalid = error ? { "aria-invalid": true as const, "aria-describedby": noteId } : {};
  if (type === "language-level") {
    const levels = value && !LEVELS.includes(value) ? [...LEVELS, value] : LEVELS;
    return (
      <div className="profile-native-field" onKeyDown={handleGlassMenuKey} data-profile-field={name} tabIndex={-1}>
        <span>{label}</span>
        <SelectMenu label={label} value={value} width={200}
          choices={[{ value: "", label: "Select proficiency" }, ...levels.map((level) => ({ value: level, label: level }))]}
          onChange={(next) => { onChange(next); onCommit(); }} />
      </div>
    );
  }
  if (type === "textarea" || type === "lines") {
    return (
      <label className="profile-native-field profile-item-wide">
        <span>{label}</span>
        <textarea className={error ? "career-textarea has-field-error" : "career-textarea"} rows={3} data-profile-field={name}
          aria-label={label} value={value} {...invalid} onChange={(event) => onChange(event.currentTarget.value)} onBlur={onCommit} />
        <FieldNote id={noteId} message={error} />
      </label>
    );
  }
  return (
    <div className="profile-entry-field">
      <GlassInput label={label} aria-label={label} inputMode={type === "url" ? "url" : undefined} data-profile-field={name} data-profile-type={type}
        className={error ? "has-field-error" : undefined} value={value} {...invalid}
        onChange={(event) => onChange(event.currentTarget.value)} onBlur={onCommit} />
      <FieldNote id={noteId} message={error} />
    </div>
  );
}

type ListProps = { section: Section; entries: DraftEntry[]; errors: Record<FieldPath, string>; controller: ProfileController };

function EntryList({ section, entries, errors, controller }: ListProps) {
  const { key, title, singular, fields } = section;
  return (
    <>
      <header className="profile-chapter-head">
        <h2>{title} <small>{entries.length}</small></h2>
        <GlassButton size="sm" icon={<Icon name="plus" />} data-profile-add={key} onClick={() => controller.add(key)}>Add {singular}</GlassButton>
      </header>
      <div className="profile-section-body">
        <div className="profile-items">
          {entries.map((entry) => {
            const first = entry.values[fields[0][0]]?.trim();
            const removeLabel = `Remove ${first || singular}`;
            return (
              <article key={entry.key} className="profile-item-card" data-profile-section={key} data-entry-key={entry.key}>
                <div className="profile-item-head">
                  <strong>{first || title}</strong>
                  <GlassButton className="profile-remove-item" size="sm" icon={<Icon name="trash" />} aria-label={removeLabel} title={removeLabel}
                    onClick={() => void controller.remove(key, entry.key)} />
                </div>
                <div className="profile-item-grid">
                  {fields.map(([name, label, type = "text"]) => (
                    <EntryField key={name} name={name} label={label} type={type} value={entry.values[name] ?? ""}
                      error={errors[entryPath(entry.key, name)]} onCommit={controller.commit}
                      onChange={(value) => controller.editEntry(key, entry.key, name, value)} />
                  ))}
                </div>
              </article>
            );
          })}
        </div>
        {!entries.length && <p className="profile-chapter-empty">No {title.toLowerCase()} added yet.</p>}
      </div>
    </>
  );
}

function SkillTags({ entries, controller }: { entries: DraftEntry[]; controller: ProfileController }) {
  return (
    <>
      <header className="profile-chapter-head">
        <h2>Skills <small>{entries.filter((entry) => entry.values.name?.trim()).length}</small></h2>
      </header>
      <ul className="profile-skill-list" aria-label="Profile skills">
        {entries.map((entry, index) => {
          const name = entry.values.name ?? "";
          const removeLabel = `Remove ${name.trim() || "skill"}`;
          return (
            <li key={entry.key} className="profile-skill-tag" data-profile-section="skills" data-entry-key={entry.key}>
              <input type="text" aria-label={`Skill name ${index + 1}`} title={name || undefined} placeholder="Skill name"
                size={Math.max(1, (name || "Skill name").length)} spellCheck={false} data-profile-field="name" value={name}
                onChange={(event) => controller.editEntry("skills", entry.key, "name", event.currentTarget.value)}
                onBlur={controller.commit}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.nativeEvent.isComposing) {
                    event.preventDefault();
                    event.currentTarget.closest("ul")?.querySelector<HTMLButtonElement>("[data-profile-add]")?.focus();
                  }
                }} />
              <button type="button" className="profile-remove-item" aria-label={removeLabel} title={removeLabel}
                onClick={() => void controller.remove("skills", entry.key)}>
                <Icon name="close" />
              </button>
            </li>
          );
        })}
        <li>
          <button type="button" className="profile-skill-add" data-profile-add="skills" onClick={() => controller.add("skills")}>
            <Icon name="plus" />Add skill
          </button>
        </li>
      </ul>
    </>
  );
}

export function ProfileSection(props: ListProps & { hidden: boolean }) {
  const { section, hidden } = props;
  return (
    <section id={`profile-panel-${section.key}`} className={`profile-chapter-panel profile-section-${section.key}`} data-section={section.key}
      role="tabpanel" aria-labelledby={`profile-tab-${section.key}`} hidden={hidden}>
      {section.key === "skills" ? <SkillTags entries={props.entries} controller={props.controller} /> : <EntryList {...props} />}
    </section>
  );
}
