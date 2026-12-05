import { useCallback, useId, useState } from "react";

/** Open collapsed sections around a field, then focus it and bring it into view. */
export function revealField(id: string): void {
  requestAnimationFrame(() => {
    const field = document.getElementById(id);
    if (!field) return;
    for (let section = field.parentElement; section; section = section.parentElement) {
      if (section instanceof HTMLDetailsElement) section.open = true;
    }
    field.focus({ preventScroll: true });
    field.scrollIntoView({ block: "nearest", inline: "nearest" });
  });
}

/**
 * Inline validation messages keyed by field. `field(key)` gives the invalid-state
 * attributes for the control, `message(key)` the note rendered after it.
 */
export function useFieldErrors<K extends string>() {
  const prefix = useId();
  const [errors, setErrors] = useState<Partial<Record<K, string>>>({});
  const set = useCallback((key: K, message: string) => setErrors((current) => ({ ...current, [key]: message })), []);
  const clear = useCallback((key: K) => setErrors((current) => {
    if (!(key in current)) return current;
    const next = { ...current };
    delete next[key];
    return next;
  }), []);
  const clearAll = useCallback(() => setErrors({}), []);
  const noteId = (key: K) => `${prefix}-${key}-error`;
  return {
    errors,
    set,
    clear,
    clearAll,
    has: (key: K) => Boolean(errors[key]),
    /** Attributes for the invalid control. */
    field: (key: K) => errors[key] ? { "aria-invalid": true as const, "aria-describedby": noteId(key) } : {},
    /** `base` plus the error class while the field is invalid. */
    hostClass: (key: K, base = "") => [base, errors[key] ? "has-field-error" : ""].filter(Boolean).join(" ") || undefined,
    message: (key: K) => errors[key] ? <p className="field-error-message" id={noteId(key)}>{errors[key]}</p> : null,
  };
}
