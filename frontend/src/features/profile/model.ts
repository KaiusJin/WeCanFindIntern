// The saved profile and the editor's draft of it. The draft keeps every field as
// the text the user typed; `toPayload` turns it back into the API shape.
import { resumeContactUrl } from "../../shared/lib/format";

export type FieldType = "text" | "list" | "lines" | "textarea" | "url" | "language-level";
export type Entry = Record<string, unknown> & { id?: string | null };

export type SectionKey = "education" | "work_experience" | "projects" | "skills" | "certifications" | "languages" | "awards";
export type Section = { key: SectionKey; title: string; singular: string; required: string; fields: [name: string, label: string, type?: FieldType][] };

export const SECTIONS: Section[] = [
  { key: "education", title: "Education", singular: "education", required: "institution", fields: [["institution", "School"], ["degree", "Degree"], ["major", "Major"], ["specialization", "Specialization"], ["minor", "Minor"], ["start_date_text", "Start date"], ["graduation_date_text", "Graduation date"], ["gpa", "GPA"], ["coursework", "Coursework", "list"]] },
  { key: "work_experience", title: "Work experience", singular: "experience", required: "company", fields: [["company", "Company"], ["title", "Role"], ["location", "Location"], ["employment_type", "Type"], ["start_date_text", "Start date"], ["end_date_text", "End date"], ["description", "Description", "textarea"], ["skills", "Skills", "list"]] },
  { key: "projects", title: "Projects", singular: "project", required: "name", fields: [["name", "Project name"], ["start_date_text", "Start date"], ["end_date_text", "End date"], ["project_url", "Project URL", "url"], ["github_url", "GitHub URL", "url"], ["skills", "Skills", "list"], ["description", "Description", "textarea"]] },
  { key: "skills", title: "Skills", singular: "skill", required: "name", fields: [["name", "Skill name"]] },
  { key: "certifications", title: "Certifications", singular: "certification", required: "name", fields: [["name", "Certification"], ["issuer", "Issuer"], ["issue_date_text", "Issue date"], ["expiry_date_text", "Expiry date"], ["credential_id", "Credential ID"], ["credential_url", "Credential URL", "url"]] },
  { key: "languages", title: "Languages", singular: "language", required: "name", fields: [["name", "Language"], ["proficiency", "Proficiency", "language-level"]] },
  { key: "awards", title: "Awards", singular: "award", required: "title", fields: [["title", "Award"], ["issuer", "Issuer"], ["date_text", "Date"], ["description", "Description", "textarea"]] },
];

export type BasicField = { id: string; key: string; label: string; type: "text" | "email" | "tel" | "url"; autoComplete?: string };
export const BASIC_GROUPS: { title: string; className?: string; fields: BasicField[] }[] = [
  {
    title: "Contact details",
    fields: [
      { id: "profile-full-name", key: "full_name", label: "Full name", type: "text", autoComplete: "name" },
      { id: "profile-preferred-name", key: "preferred_name", label: "Preferred name", type: "text", autoComplete: "nickname" },
      { id: "profile-email", key: "email", label: "Email", type: "email", autoComplete: "email" },
      { id: "profile-phone", key: "phone", label: "Phone", type: "tel", autoComplete: "tel" },
    ],
  },
  {
    title: "Location",
    className: "profile-address-fields",
    fields: [
      { id: "profile-city", key: "city", label: "City", type: "text", autoComplete: "address-level2" },
      { id: "profile-region", key: "region", label: "Region", type: "text", autoComplete: "address-level1" },
      { id: "profile-country", key: "country", label: "Country", type: "text", autoComplete: "country-name" },
    ],
  },
  {
    title: "Links",
    className: "profile-link-fields",
    fields: [
      { id: "profile-linkedin", key: "linkedin_url", label: "LinkedIn", type: "url" },
      { id: "profile-github", key: "github_url", label: "GitHub", type: "url" },
      { id: "profile-portfolio", key: "portfolio_url", label: "Portfolio", type: "url" },
    ],
  },
];
export const BASIC_FIELDS = BASIC_GROUPS.flatMap((group) => group.fields);

export type Profile = {
  schema_version?: string;
  basics?: Record<string, string | null | undefined>;
  completion_percent?: number;
} & Partial<Record<SectionKey, Entry[]>>;

export function emptyProfile(): Profile {
  return { schema_version: "profile.v1", basics: {}, education: [], work_experience: [], projects: [], skills: [], certifications: [], languages: [], awards: [] };
}

/** One editable entry: a stable key, the saved object it came from, and its field text. */
export type DraftEntry = { key: string; source: Entry; values: Record<string, string> };
export type Draft = { basics: Record<string, string>; sections: Record<SectionKey, DraftEntry[]> };

let nextEntryKey = 0;
export const newEntryKey = () => `entry-${++nextEntryKey}`;

export function fieldType(section: SectionKey, name: string): FieldType {
  return SECTIONS.find((item) => item.key === section)?.fields.find(([field]) => field === name)?.[2] ?? "text";
}

function fieldText(value: unknown, type: FieldType): string {
  if (Array.isArray(value)) return value.join(type === "lines" ? "\n" : ", ");
  return value == null ? "" : String(value);
}

export function draftEntry(section: Section, source: Entry = {}): DraftEntry {
  return {
    key: newEntryKey(),
    source,
    values: Object.fromEntries(section.fields.map(([name, , type = "text"]) => [name, fieldText(source[name], type)])),
  };
}

export function toDraft(profile: Profile): Draft {
  return {
    basics: Object.fromEntries(BASIC_FIELDS.map(({ key }) => [key, profile.basics?.[key] || ""])),
    sections: Object.fromEntries(SECTIONS.map((section) => [section.key, (profile[section.key] || []).map((entry) => draftEntry(section, entry))])) as Draft["sections"],
  };
}

function fieldValue(text: string, type: FieldType | BasicField["type"]): unknown {
  const value = text.trim();
  if (type === "list") return value.split(",").map((part) => part.trim()).filter(Boolean);
  if (type === "lines") return value.split("\n").map((part) => part.trim()).filter(Boolean);
  // A pending invalid address is kept as typed; saving validates first.
  if (type === "url" && value) return resumeContactUrl(value) || value;
  return value || null;
}

/**
 * The API payload for a draft. `entryKeys` lists, per section, the draft entry
 * behind each payload item, so a response or a validation error can be matched
 * back to the entry it belongs to. Blank skills are left out.
 */
export function toPayload(draft: Draft, base: Profile | null): { payload: Profile; entryKeys: Record<SectionKey, string[]> } {
  const payload: Profile = { ...structuredClone(base || emptyProfile()), basics: { ...(base?.basics || {}) } };
  for (const field of BASIC_FIELDS) payload.basics![field.key] = fieldValue(draft.basics[field.key] || "", field.type) as string | null;
  payload.basics!.full_name ||= "";
  const entryKeys = {} as Record<SectionKey, string[]>;
  for (const section of SECTIONS) {
    const items: Entry[] = [];
    entryKeys[section.key] = [];
    for (const entry of draft.sections[section.key]) {
      if (section.key === "skills") {
        const name = (entry.values.name || "").trim();
        if (!name) continue;
        items.push({ name, id: (entry.source.id as string | undefined) || null });
      } else {
        const item: Entry = { ...entry.source };
        for (const [name, , type = "text"] of section.fields) item[name] = fieldValue(entry.values[name] || "", type);
        item[section.required] ??= "";
        items.push(item);
      }
      entryKeys[section.key].push(entry.key);
    }
    payload[section.key] = items;
  }
  delete payload.completion_percent;
  return { payload, entryKeys };
}

// The address rule browsers use for <input type="email">.
const EMAIL = /^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*$/;

export function formatError(type: string, text: string): string {
  const value = text.trim();
  if (!value) return "";
  if (type === "email" && !EMAIL.test(value)) return "Enter an email address, such as name@example.com.";
  if (type === "url" && !resumeContactUrl(value)) return "Enter a website address, such as github.com/your-name.";
  return "";
}

/** Where an error is shown: `basics.<key>` or `<entryKey>.<field>`. */
export type FieldPath = string;
export const basicPath = (key: string): FieldPath => `basics.${key}`;
export const entryPath = (entryKey: string, field: string): FieldPath => `${entryKey}.${field}`;

/** Every malformed email or web address in the draft, in reading order. */
export function formatErrors(draft: Draft): Record<FieldPath, string> {
  const errors: Record<FieldPath, string> = {};
  for (const field of BASIC_FIELDS) {
    const message = formatError(field.type, draft.basics[field.key] || "");
    if (message) errors[basicPath(field.key)] = message;
  }
  for (const section of SECTIONS) {
    for (const entry of draft.sections[section.key]) {
      for (const [name, , type] of section.fields) {
        const message = formatError(type ?? "text", entry.values[name] || "");
        if (message) errors[entryPath(entry.key, name)] = message;
      }
    }
  }
  return errors;
}

/** The chapter that holds a field path. */
export function chapterOf(draft: Draft, path: FieldPath): "basics" | SectionKey {
  const [head] = path.split(".");
  if (head === "basics") return "basics";
  return SECTIONS.find((section) => draft.sections[section.key].some((entry) => entry.key === head))?.key ?? "basics";
}

export function completionPercent(draft: Draft): number {
  const checks = [
    draft.basics.full_name?.trim(),
    draft.basics.email?.trim(),
    ...SECTIONS.map((section) => section.key === "skills"
      ? draft.sections.skills.some((entry) => entry.values.name?.trim())
      : draft.sections[section.key].length),
  ];
  return Math.round((checks.filter(Boolean).length / checks.length) * 100);
}

/** An import draft laid over the saved profile: filled basics win, imported sections replace. */
export function mergeImport(saved: Profile | null, draft: Profile): Profile {
  const merged = structuredClone(saved || emptyProfile());
  merged.basics = { ...(saved?.basics || {}), ...Object.fromEntries(Object.entries(draft.basics || {}).filter(([, value]) => value != null && value !== "")) };
  for (const section of SECTIONS) if (draft[section.key]?.length) merged[section.key] = draft[section.key];
  merged.schema_version = "profile.v1";
  return merged;
}

export function identity(basics: Record<string, string>) {
  const name = basics.preferred_name?.trim() || basics.full_name?.trim() || "";
  const parts = name.split(/\s+/).filter(Boolean);
  const initials = (parts.length > 1 ? [parts[0], parts.at(-1)!] : parts).map((part) => Array.from(part)[0]).join("").toLocaleUpperCase();
  const location = ["city", "region", "country"].map((key) => basics[key]?.trim()).filter(Boolean).join(", ");
  return { name: name || "Your profile", initials, location };
}

export type ValidationIssue = { loc?: (string | number)[]; msg?: string };

/** Field paths for server validation issues, using the entry keys sent with the payload. */
export function issuePaths(issues: ValidationIssue[], entryKeys: Record<SectionKey, string[]>): [FieldPath, string][] {
  const found: [FieldPath, string][] = [];
  for (const issue of issues) {
    const [section, index, field] = (issue.loc || []).filter((part) => part !== "body");
    const message = issue.msg || "Check this value.";
    if (section === "basics" && typeof index === "string" && BASIC_FIELDS.some((item) => item.key === index)) {
      found.push([basicPath(index), message]);
    } else if (typeof index === "number" && typeof field === "string") {
      const key = entryKeys[section as SectionKey]?.[index];
      if (key) found.push([entryPath(key, field), message]);
    }
  }
  return found;
}
