export type TelemetryEventType =
  | "impression"
  | "open"
  | "dwell"
  | "save"
  | "unsave"
  | "dismiss"
  | "apply"
  | "interview"
  | "offer"
  | "reject"
  | "more_like"
  | "less_like";

export type TelemetrySurface =
  | "jobs_board"
  | "waterlooworks_board"
  | "assistant"
  | "plan"
  | "tracker";

export type DismissReason =
  | "location"
  | "seniority"
  | "company"
  | "role"
  | "work_mode"
  | "compensation"
  | "other";

export type TelemetryEvent = {
  event_type: TelemetryEventType;
  job_source: "public" | "waterloo_work";
  job_id: string;
  surface: TelemetrySurface;
  request_id?: string | null;
  rank?: number | null;
  dwell_ms?: number | null;
  reason?: DismissReason | null;
  reason_text?: string | null;
  occurred_at?: string;
};

const MAX_BATCH = 20;
const FLUSH_INTERVAL_MS = 2000;
const MIN_DWELL_MS = 3000;

export type TelemetrySender = (events: TelemetryEvent[]) => Promise<unknown>;
export type TelemetryBeacon = (events: TelemetryEvent[]) => boolean;

type QueueOptions = {
  send?: TelemetrySender;
  beacon?: TelemetryBeacon;
  flushIntervalMs?: number;
  maxBatch?: number;
};

export function createTelemetryQueue(options: QueueOptions = {}) {
  let send: TelemetrySender = options.send || (async () => undefined);
  let beacon: TelemetryBeacon = options.beacon || (() => false);
  const intervalMs = options.flushIntervalMs ?? FLUSH_INTERVAL_MS;
  const maxBatch = options.maxBatch ?? MAX_BATCH;

  let buffer: TelemetryEvent[] = [];
  let timer: ReturnType<typeof setTimeout> | null = null;

  const clearTimer = () => {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
  };

  async function flush(): Promise<void> {
    clearTimer();
    if (!buffer.length) return;
    const batch = buffer.splice(0, maxBatch);
    try {
      await send(batch);
    } catch {
      /* Telemetry is best-effort and never interrupts user flows. */
    }
    if (buffer.length > 0) {
      timer = setTimeout(() => void flush(), intervalMs);
    }
  }

  function flushBeacon(): void {
    clearTimer();
    if (!buffer.length) return;
    const batch = buffer.splice(0, 100);
    if (!beacon(batch)) {
      void send(batch).catch(() => {});
    }
  }

  function enqueue(event: TelemetryEvent): void {
    if (event.event_type === "dwell" && (event.dwell_ms ?? 0) < MIN_DWELL_MS) return;
    buffer.push({ occurred_at: new Date().toISOString(), ...event });
    if (buffer.length >= maxBatch) {
      void flush();
    } else if (timer === null) {
      timer = setTimeout(() => void flush(), intervalMs);
    }
  }

  function configure(nextSend: TelemetrySender, nextBeacon?: TelemetryBeacon): void {
    send = nextSend;
    if (nextBeacon) beacon = nextBeacon;
  }

  return {
    enqueue,
    flush,
    flushBeacon,
    configure,
    pending: () => buffer.length,
    dispose: clearTimer,
  };
}

const defaultQueue = createTelemetryQueue();

if (typeof document !== "undefined") {
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") defaultQueue.flushBeacon();
  });
}
if (typeof window !== "undefined") {
  window.addEventListener("pagehide", () => defaultQueue.flushBeacon());
}

export function configureTelemetry(send: TelemetrySender, beacon?: TelemetryBeacon): void {
  defaultQueue.configure(send, beacon);
}

export function trackEvent(event: TelemetryEvent): void {
  defaultQueue.enqueue(event);
}

export function flushTelemetry(): Promise<void> {
  return defaultQueue.flush();
}
