import { useEffect, useRef } from "react";
import { on, type AppEvents } from "../events";

/** Subscribe to an app event for the lifetime of the component. */
export function useAppEvent<K extends keyof AppEvents>(name: K, listener: (payload: AppEvents[K]) => void): void {
  const latest = useRef(listener);
  latest.current = listener;
  useEffect(() => on(name, (payload) => latest.current(payload)), [name]);
}
