import { useCallback, useEffect, useRef, useState } from "react";

type Options = { pending?: string; success?: string; resetAfter?: number };

/**
 * Pending/success state for a button whose action saves something. Edits made while
 * the request runs (call `reset`) cancel its success label, so an older response
 * cannot mark newer input as saved.
 */
export function useActionFeedback(idle: string, { pending = "Saving…", success = "Saved", resetAfter = 0 }: Options = {}) {
  const [state, setState] = useState<"idle" | "pending" | "success">("idle");
  const revision = useRef(0);
  const running = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);

  const reset = useCallback(() => {
    revision.current++;
    clearTimeout(timer.current);
    if (!running.current) setState("idle");
  }, []);

  /** Run `task`; it returns true when the action succeeded. */
  const run = useCallback(async (task: () => Promise<boolean | void>) => {
    if (running.current) return false;
    clearTimeout(timer.current);
    running.current = true;
    const started = revision.current;
    setState("pending");
    let succeeded = false;
    try {
      succeeded = (await task()) !== false;
    } finally {
      running.current = false;
      const current = succeeded && revision.current === started;
      setState(current ? "success" : "idle");
      if (current && resetAfter) timer.current = setTimeout(() => setState("idle"), resetAfter);
    }
    return succeeded;
  }, [resetAfter]);

  const text = state === "pending" ? pending : state === "success" ? success : idle;
  const buttonProps = {
    disabled: state === "pending",
    "aria-busy": state === "pending" ? true : undefined,
    "data-action-feedback": "",
    "data-feedback": state === "idle" ? undefined : state,
  } as const;
  return { state, text, run, reset, buttonProps };
}
