// Toasts, decision sheets and screen-reader announcements. Toasts live in a manual
// popover that moves into the topmost modal dialog, so they stay visible above it.
import { createStore } from "../lib/store";
import { errorMessage } from "../lib/http";

export type Decision = {
  title: string;
  message: string;
  kind?: "fault";
  confirmLabel?: string;
  destructive?: boolean;
};

export type DecisionRequest = Decision & { id: number; resolve: (accepted: boolean) => void; trigger: HTMLElement | null };

export const decisionQueue = createStore<DecisionRequest[]>([]);
let nextDecisionId = 0;

/** Ask the user to confirm. Resolves false when dismissed. */
export function confirmDecision(decision: Decision): Promise<boolean> {
  return new Promise((resolve) => {
    const trigger = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    decisionQueue.set((items) => [...items, { ...decision, id: ++nextDecisionId, resolve, trigger }]);
  });
}

export function showSystemFault(message: unknown, { title = "Application problem", guidance }: { title?: string; guidance?: string } = {}) {
  return confirmDecision({
    kind: "fault",
    title,
    message: [errorMessage(message, String(message)), guidance].filter(Boolean).join("\n\n"),
    confirmLabel: "Done",
  });
}

let statusRegion: HTMLDivElement | undefined;

/** Announce a visible state change without adding another visual notification. */
export function announceStatus(message: string): void {
  if (!statusRegion) {
    statusRegion = document.createElement("div");
    statusRegion.className = "feedback-announcement";
    statusRegion.setAttribute("role", "status");
    statusRegion.setAttribute("aria-atomic", "true");
    document.body.append(statusRegion);
  }
  const region = statusRegion;
  region.textContent = "";
  queueMicrotask(() => { region.textContent = message; });
}

type ToastOptions = { title?: string; variant?: "info" | "success" | "error"; action?: { label: string; onClick: () => void } };
type Notice = { start(): void; dismiss(): void };

const notices = new Map<unknown, Notice>();
let toastHost: HTMLDivElement | undefined;

function placeToastHost(host: HTMLDivElement) {
  const modal = Array.from(document.querySelectorAll("dialog:modal")).at(-1);
  const parent = modal || document.body;
  if (host.parentNode !== parent) parent.append(host);
  if (!host.matches(":popover-open")) host.showPopover();
}

export function showToast(message: unknown, { title, variant = "info", action }: ToastOptions = {}): void {
  const detail = String((message as Error)?.message || message || "").trim();
  if (!detail && !title) return;
  const key = action ? Symbol() : JSON.stringify([variant, title, detail]);
  if (!toastHost) {
    toastHost = document.createElement("div");
    toastHost.className = "toast-region";
    toastHost.popover = "manual";
    toastHost.setAttribute("aria-label", "Notifications");
    const host = toastHost;
    document.addEventListener("close", (event) => {
      if (event.target === host.parentElement && notices.size) placeToastHost(host);
    }, true);
  }
  const host = toastHost;
  placeToastHost(host);
  if (notices.has(key)) {
    notices.get(key)!.start();
    return;
  }

  const notice = document.createElement("div");
  notice.className = "feedback-toast";
  notice.dataset.variant = variant;
  const copy = document.createElement("div");
  copy.className = "toast-copy";
  copy.setAttribute("role", variant === "error" ? "alert" : "status");
  const close = document.createElement("button");
  close.type = "button";
  close.setAttribute("aria-label", "Dismiss notification");
  close.textContent = "×";
  notice.append(copy, close);
  host.append(notice);
  if (title) {
    const heading = document.createElement("strong");
    heading.textContent = title;
    copy.append(heading);
  }
  if (detail && detail !== title) {
    const text = document.createElement("span");
    text.textContent = detail;
    copy.append(text);
  }
  if (action) {
    const link = document.createElement("button");
    link.type = "button";
    link.className = "toast-action";
    link.textContent = action.label;
    link.addEventListener("click", () => { dismiss(); action.onClick(); });
    notice.append(link);
  }

  let timer: ReturnType<typeof setTimeout> | undefined;
  function stop() { clearTimeout(timer); }
  function start() {
    stop();
    if (!notice.matches(":hover, :focus-within")) timer = setTimeout(dismiss, variant === "error" ? 6500 : 4200);
  }
  function dismiss() {
    stop();
    notices.delete(key);
    notice.remove();
    if (!notices.size) host.hidePopover();
  }
  notices.set(key, { start, dismiss });
  if (notices.size > 2) notices.values().next().value!.dismiss();
  close.addEventListener("click", dismiss);
  notice.addEventListener("mouseenter", stop);
  notice.addEventListener("mouseleave", start);
  notice.addEventListener("focusin", stop);
  notice.addEventListener("focusout", () => queueMicrotask(start));
  start();
}

export function showErrorToast(error: unknown, { title }: { title?: string } = {}): void {
  showToast(errorMessage(error), { title, variant: "error" });
}
