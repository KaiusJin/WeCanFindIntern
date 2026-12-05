import { useEffect, useMemo, useRef } from "react";

/** A stable function that runs the latest `action` after `waitMs` of quiet. */
export function useDebouncedCallback<A extends unknown[]>(action: (...args: A) => void, waitMs: number) {
  const latest = useRef(action);
  latest.current = action;
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  return useMemo(() => {
    const run = (...args: A) => {
      clearTimeout(timer.current);
      timer.current = setTimeout(() => latest.current(...args), waitMs);
    };
    run.cancel = () => clearTimeout(timer.current);
    return run;
  }, [waitMs]);
}
