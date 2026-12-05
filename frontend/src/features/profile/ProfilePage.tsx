import type { KeyboardEvent } from "react";
import { useTabEnter } from "../../shared/lib/navigation";
import { Icon } from "../../shared/ui/Icon";
import { ProfileBasics } from "./components/ProfileBasics";
import { ProfileSection } from "./components/ProfileEntries";
import { ProfileImport } from "./components/ProfileImport";
import { chapterOf, identity, SECTIONS } from "./model";
import { useProfileEditor, type Chapter } from "./useProfileEditor";

const CHAPTERS: [Chapter, string][] = [["basics", "Personal details"], ...SECTIONS.map((section): [Chapter, string] => [section.key, section.title])];

export function ProfilePage() {
  const editor = useProfileEditor();
  const { controller, draft, errors, chapter, setChapter, status, importDraft, applying, completion } = editor;
  useTabEnter("tab-profile", () => void controller.load());

  const person = identity(draft.basics);
  const invalidChapters = new Set(Object.keys(errors).map((path) => chapterOf(draft, path)));
  const subject = importDraft ? "Draft" : "Profile";
  const completionText = completion === 100 ? `${subject} complete` : `${subject} ${completion}% complete`;

  function onTabKey(event: KeyboardEvent<HTMLDivElement>) {
    const index = CHAPTERS.findIndex(([key]) => `profile-tab-${key}` === (event.target as HTMLElement).id);
    if (index < 0) return;
    const destinations: Record<string, number> = {
      ArrowRight: (index + 1) % CHAPTERS.length,
      ArrowLeft: (index - 1 + CHAPTERS.length) % CHAPTERS.length,
      Home: 0,
      End: CHAPTERS.length - 1,
    };
    if (!(event.key in destinations)) return;
    event.preventDefault();
    const [key] = CHAPTERS[destinations[event.key]];
    setChapter(key);
    document.getElementById(`profile-tab-${key}`)?.focus();
  }

  return (
    <section className="profile-workspace">
      <header className="profile-identity">
        <div className="profile-signature">
          <span className="profile-monogram" aria-hidden="true">
            <span id="profile-initials">{person.initials}</span>
            <Icon name="profile" />
          </span>
          <div>
            <h1 id="profile-display-name">{person.name}</h1>
            <div className="profile-byline">
              <span className="profile-completion" role="status" hidden={!status.text} data-complete={completion === 100 ? "" : undefined}>
                <Icon name="check" />
                <span id="profile-completion-label">{completionText}</span>
              </span>
              <span id="profile-display-location" hidden={!person.location}>{person.location}</span>
            </div>
          </div>
        </div>
        <div className="profile-header-tools">
          <div id="profile-import-sheet-controls" className="profile-import-actions">
            <ProfileImport controller={controller} importDraft={importDraft} applying={applying} />
          </div>
          <span id="profile-save-status" className="inline-save-status" role="status" aria-atomic="true" data-state={status.state}>{status.text}</span>
        </div>
      </header>
      <div className="profile-editor-panel">
        <div className="profile-chapter-tabs glass" id="profile-chapters" role="tablist" aria-label="Profile sections" onKeyDown={onTabKey}>
          {CHAPTERS.map(([key, title]) => {
            const invalid = invalidChapters.has(key);
            return (
              <button key={key} type="button" role="tab" id={`profile-tab-${key}`} aria-controls={`profile-panel-${key}`}
                aria-selected={chapter === key} tabIndex={chapter === key ? 0 : -1} data-has-errors={invalid ? "" : undefined}
                aria-description={invalid ? "Contains a field to review" : undefined} onClick={() => setChapter(key)}>
                {title}
              </button>
            );
          })}
        </div>
        <div className="profile-document">
          <section id="profile-panel-basics" className="profile-basics" role="tabpanel" aria-labelledby="profile-tab-basics"
            data-section="basics" hidden={chapter !== "basics"}>
            <div id="profile-basics-fields"><ProfileBasics values={draft.basics} errors={errors} controller={controller} /></div>
          </section>
          <div id="profile-repeat-sections">
            {SECTIONS.map((section) => (
              <ProfileSection key={section.key} section={section} entries={draft.sections[section.key]} errors={errors}
                controller={controller} hidden={chapter !== section.key} />
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
