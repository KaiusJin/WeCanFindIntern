// Cross-feature events. Features broadcast changes here instead of importing each other.
// Payloads stay plain data so the bus has no dependency on any feature.

export type JobContext = {
  id: string;
  source: "public" | "waterloo_work";
  title: string;
  company: string;
  location?: string;
  workMode?: string;
  applicationDeadline?: string | null;
  /** The full job description text handed to career tools and the assistant. */
  jd: string;
};

export type CareerTarget = "resume-match" | "interview" | "cover-letter" | "assistant";

export interface AppEvents {
  /** Tracker data changed; anything showing bookmarks or applications should reload. */
  "applications:changed": void;
  /** Open the Applications workspace, optionally on one application. */
  "applications:open": { applicationId: string | null };
  /** Hand a job to a career tool or the assistant. */
  "job:send-to": { target: CareerTarget; job: JobContext };
  /** The saved profile changed. */
  "profile:changed": void;
  /** AI settings changed. */
  "settings:changed": void;
  /** Public jobs were refreshed by the background sync. */
  "jobs:synced": void;
}

type Listener<K extends keyof AppEvents> = (payload: AppEvents[K]) => void;
const listeners = new Map<keyof AppEvents, Set<Listener<never>>>();

export function emit<K extends keyof AppEvents>(...[name, payload]: AppEvents[K] extends void ? [K] : [K, AppEvents[K]]): void {
  listeners.get(name)?.forEach((listener) => (listener as Listener<K>)(payload as AppEvents[K]));
}

export function on<K extends keyof AppEvents>(name: K, listener: Listener<K>): () => void {
  let set = listeners.get(name);
  if (!set) listeners.set(name, (set = new Set()));
  set.add(listener as Listener<never>);
  return () => set!.delete(listener as Listener<never>);
}
