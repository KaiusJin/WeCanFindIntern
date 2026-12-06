// Display formatting shared by every feature. Pure functions only.

const CANONICAL_LABELS: Record<string, string> = {
  co_op: "Co-op",
  new_grad: "New grad",
  full_time: "Full-time",
  part_time: "Part-time",
};

export function label(value: string | null | undefined): string {
  if (!value) return "Unspecified";
  if (CANONICAL_LABELS[value]) return CANONICAL_LABELS[value];
  return value.split("_").map((part) => part.charAt(0).toUpperCase() + part.slice(1)).join(" ");
}

export function workModeLabel(value: string | null | undefined): string {
  const map: Record<string, string> = { remote: "Remote", hybrid: "Hybrid", in_person: "In-person", onsite: "In-person", unknown: "Work mode not specified" };
  return (value && map[value]) || label(value);
}

const SKILL_LABELS: Record<string, string> = {
  cpp: "C++", cplusplus: "C++", csharp: "C#", dotnet: ".NET", nodejs: "Node.js",
  nextjs: "Next.js", graphql: "GraphQL", grpc: "gRPC", html: "HTML", css: "CSS",
  javascript: "JavaScript", typescript: "TypeScript", postgresql: "PostgreSQL",
  sql_server: "SQL Server", bigquery: "BigQuery", github_actions: "GitHub Actions",
  gitlab_ci: "GitLab CI", argocd: "Argo CD", power_bi: "Power BI",
  scikit_learn: "scikit-learn", hugging_face: "Hugging Face", llm: "LLM",
  ai_agents: "AI Agents", llamaindex: "LlamaIndex", semantic_kernel: "Semantic Kernel",
  azure_openai: "Azure OpenAI", vertex_ai: "Vertex AI", vector_database: "Vector Database",
  vector_search: "Vector Search", prompt_engineering: "Prompt Engineering",
  function_calling: "Function Calling", tool_calling: "Tool Calling", mcp: "MCP",
  fine_tuning: "Fine-tuning", model_evaluation: "Model Evaluation",
  microsoft_office: "Microsoft Office", microsoft_365: "Microsoft 365", microsoft_word: "Microsoft Word",
  microsoft_teams: "Microsoft Teams", google_workspace: "Google Workspace", google_docs: "Google Docs",
  google_sheets: "Google Sheets", google_slides: "Google Slides", sharepoint: "SharePoint",
  onedrive: "OneDrive", macos: "macOS", ios: "iOS", android: "Android", red_hat: "Red Hat",
  chrome_os: "Chrome OS",
};

export function skillLabel(value: string | null | undefined): string {
  if (!value) return "";
  const normalized = String(value).toLowerCase().replaceAll("_", " ");
  return SKILL_LABELS[String(value).toLowerCase()]
    || normalized.split(" ").map((part) => part.charAt(0).toUpperCase() + part.slice(1)).join(" ");
}

// Feed source keys whose plain title-casing reads wrong.
const SOURCE_NAMES: Record<string, string> = {
  linkedin: "LinkedIn", builtin: "Built In", successfactors: "SuccessFactors", icims: "iCIMS",
  smartrecruiters: "SmartRecruiters", jazzhr: "JazzHR", bamboohr: "BambooHR", tiktok: "TikTok",
  bytedance: "ByteDance", ycombinator: "Y Combinator", taleo_enterprise: "Taleo", ukg: "UKG",
  adp: "ADP", welcometothejungle: "Welcome to the Jungle", isolved_hire: "isolved Hire",
  zoho_recruit: "Zoho Recruit", catsone: "CATS", jobbankca: "Job Bank", join_com: "JOIN",
  feishu_hire: "Feishu Hire", pageup: "PageUp", applitrack: "AppliTrack", peopleadmin: "PeopleAdmin",
  applicantpro: "ApplicantPro", careerplug: "CareerPlug", hiringthing: "HiringThing", talentbrew: "TalentBrew",
};

const COUNTRY_DISPLAY = typeof Intl !== "undefined" && typeof Intl.DisplayNames === "function"
  ? new Intl.DisplayNames(["en"], { type: "region" })
  : null;

const US_REGION_NAMES: Record<string, string> = {
  AL: "Alabama", AK: "Alaska", AZ: "Arizona", AR: "Arkansas", CA: "California", CO: "Colorado", CT: "Connecticut",
  DE: "Delaware", DC: "District of Columbia", FL: "Florida", GA: "Georgia", HI: "Hawaii", ID: "Idaho", IL: "Illinois",
  IN: "Indiana", IA: "Iowa", KS: "Kansas", KY: "Kentucky", LA: "Louisiana", ME: "Maine", MD: "Maryland", MA: "Massachusetts",
  MI: "Michigan", MN: "Minnesota", MS: "Mississippi", MO: "Missouri", MT: "Montana", NE: "Nebraska", NV: "Nevada",
  NH: "New Hampshire", NJ: "New Jersey", NM: "New Mexico", NY: "New York", NC: "North Carolina", ND: "North Dakota",
  OH: "Ohio", OK: "Oklahoma", OR: "Oregon", PA: "Pennsylvania", RI: "Rhode Island", SC: "South Carolina",
  SD: "South Dakota", TN: "Tennessee", TX: "Texas", UT: "Utah", VT: "Vermont", VA: "Virginia", WA: "Washington",
  WV: "West Virginia", WI: "Wisconsin", WY: "Wyoming",
};

const CA_REGION_NAMES: Record<string, string> = {
  AB: "Alberta", BC: "British Columbia", MB: "Manitoba", NB: "New Brunswick", NL: "Newfoundland and Labrador",
  NS: "Nova Scotia", NT: "Northwest Territories", NU: "Nunavut", ON: "Ontario", PE: "Prince Edward Island",
  QC: "Quebec", SK: "Saskatchewan", YT: "Yukon",
};

export function countryLabel(value: string | null | undefined): string {
  const code = String(value || "").trim().toUpperCase();
  if (!code) return "";
  if (code.length === 2 && COUNTRY_DISPLAY) {
    try {
      return COUNTRY_DISPLAY.of(code) || code;
    } catch {
      return code;
    }
  }
  return code;
}

export function regionLabel(value: string | null | undefined): string {
  const raw = String(value || "").trim();
  if (!raw) return "";
  const [regionPart, countryPart] = raw.split(",").map((part) => part.trim().toUpperCase());
  if (countryPart === "US" && US_REGION_NAMES[regionPart]) return `${US_REGION_NAMES[regionPart]}, US`;
  if (countryPart === "CA" && CA_REGION_NAMES[regionPart]) return `${CA_REGION_NAMES[regionPart]}, CA`;
  if (countryPart) return `${regionPart}, ${countryPart}`;
  return US_REGION_NAMES[regionPart] || CA_REGION_NAMES[regionPart] || raw;
}

export function sourceNames(sources: { source: string }[] | null | undefined): string {
  return [...new Set((sources || []).map((source) => SOURCE_NAMES[source.source] || label(source.source)))].join(" · ");
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "Date not specified";
  // Date-only posting fields describe a calendar day, independent of timezone.
  const date = new Date(/^\d{4}-\d{2}-\d{2}$/.test(value) ? value + "T12:00:00" : value);
  if (Number.isNaN(date.getTime())) return "Date not specified";
  return new Intl.DateTimeFormat("en-CA", { year: "numeric", month: "short", day: "numeric" }).format(date);
}

export function formatRelativeTime(dateValue: string | number | Date | null | undefined): string {
  if (!dateValue) return "recently";
  const date = new Date(dateValue);
  const diffSec = Math.max(0, Math.floor((Date.now() - date.getTime()) / 1000));
  if (diffSec < 60) return "just now";
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}min ago`;
  const diffHour = Math.floor(diffMin / 60);
  if (diffHour < 24) return `${diffHour}h ago`;
  const diffDay = Math.floor(diffHour / 24);
  if (diffDay < 30) return `${diffDay}d ago`;
  const diffMonth = Math.floor(diffDay / 30);
  if (diffMonth < 12) return `${diffMonth}mo ago`;
  return `${Math.floor(diffMonth / 12)}y ago`;
}

export type Salary = {
  // Pydantic serializes Decimal values as strings; local adapters may use numbers.
  minimum?: number | string | null;
  maximum?: number | string | null;
  interval?: string | null;
  currency?: string | null;
  annualized_minimum?: number | string | null;
  annualized_maximum?: number | string | null;
};

// Public feed salaries are hourly {minimum, maximum} with no interval or currency.
// WaterlooWorks salaries keep their interval, currency and annualized values.
export function formatSalary(salary: Salary | null | undefined): string {
  if (!salary || (salary.minimum == null && salary.maximum == null && salary.annualized_minimum == null && salary.annualized_maximum == null)) return "Salary not disclosed";
  const rawValues = [salary.minimum, salary.maximum].filter((value) => value != null).map(Number);
  if (rawValues.some((value) => !Number.isFinite(value) || value < 0)) return "Salary not disclosed";
  // Plausibility validation belongs to the backend salary domain. The browser
  // only guards malformed transport values before formatting them.
  const isHourly = !salary.interval || salary.interval === "hourly";
  const hourlyMinimum = isHourly
    ? salary.minimum
    : (salary.annualized_minimum == null ? null : Number(salary.annualized_minimum) / 2080);
  const hourlyMaximum = isHourly
    ? salary.maximum
    : (salary.annualized_maximum == null ? null : Number(salary.annualized_maximum) / 2080);
  if (hourlyMinimum == null && hourlyMaximum == null) return "Salary not disclosed";
  const currency = salary.currency || "";
  const symbol = ({ CAD: "$", USD: "$", GBP: "£", EUR: "€" } as Record<string, string>)[currency] || "$";
  const min = hourlyMinimum == null ? "" : `${symbol}${Number(hourlyMinimum).toFixed(2)}`;
  const max = hourlyMaximum == null ? "" : `${symbol}${Number(hourlyMaximum).toFixed(2)}`;
  const range = min && max ? `${min}–${max}` : (min ? `from ${min}` : `up to ${max}`);
  return `${currency} ${range}/hour`.trim();
}

// Résumés often omit the scheme when displaying a profile or portfolio link.
export function resumeContactUrl(rawValue: unknown): string {
  const value = String(rawValue ?? "").trim();
  if (!value || /\s|\\/.test(value)) return "";
  const hasScheme = /^[a-z][a-z0-9+.-]*:/i.test(value);
  if (hasScheme && !/^https?:\/\/[^/]/i.test(value)) return "";
  if (!hasScheme && /^[./?#:]/.test(value)) return "";
  try {
    const url = new URL(hasScheme ? value : "https://" + value);
    if (url.username || url.password || (!hasScheme && !url.hostname.includes("."))) return "";
    if (url.hostname.startsWith(".") || url.hostname.includes("..")) return "";
    return url.href;
  } catch {
    return "";
  }
}
