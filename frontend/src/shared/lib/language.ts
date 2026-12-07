/** Language for Agent workflows started outside a chat message: the system locale. */
export function preferredLanguage(): "zh" | "en" {
  const locale = typeof navigator === "undefined" ? "" : navigator.language || "";
  return locale.toLowerCase().startsWith("zh") ? "zh" : "en";
}
