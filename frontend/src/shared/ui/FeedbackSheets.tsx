import { GlassButton, GlassSheet } from "@zakisheriff/liquid-glass";
import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { useStore } from "../lib/store";
import { decisionQueue, type DecisionRequest } from "./feedback";

function DecisionSheet({ request, onDone }: { request: DecisionRequest; onDone: () => void }) {
  const [dialog, setDialog] = useState<HTMLDialogElement | null>(null);
  const [open, setOpen] = useState(true);
  const answer = useRef<boolean | null>(null);
  const isFault = request.kind === "fault";
  const firstButton = useRef<HTMLButtonElement>(null);

  useLayoutEffect(() => {
    if (dialog && !dialog.open) dialog.showModal();
  }, [dialog]);

  function respond(accepted: boolean) {
    if (answer.current !== null) return;
    answer.current = accepted;
    setOpen(false);
  }

  const contentRef = useCallback((content: HTMLDivElement | null) => {
    if (!content) return;
    // The outer native dialog keeps focus and other open panels in the right
    // order. The library supplies the draggable sheet and its exit animation.
    const surface = content.closest(".lg-sheet")!;
    surface.setAttribute("role", "document");
    surface.removeAttribute("aria-modal");
    const frame = requestAnimationFrame(() => firstButton.current?.focus({ preventScroll: true }));
    return () => {
      cancelAnimationFrame(frame);
      if (answer.current === null) return;
      dialog?.close();
      if (request.trigger?.isConnected) request.trigger.focus({ preventScroll: true });
      request.resolve(answer.current);
      onDone();
    };
  }, [request, dialog, onDone]);

  return (
    <dialog ref={setDialog} className="app-modal-sheet feedback-sheet" aria-labelledby="feedback-sheet-title"
      aria-describedby="feedback-sheet-message" onCancel={(event) => { event.preventDefault(); respond(false); }}
      onClick={(event) => { if (event.target === event.currentTarget) respond(false); }}>
      {dialog && <GlassSheet open={open} container={dialog} onClose={() => respond(false)} aria-label={request.title}>
        <div ref={contentRef} className="feedback-sheet-content">
          <h2 id="feedback-sheet-title">{request.title}</h2>
          <p id="feedback-sheet-message">{request.message}</p>
          <div className="feedback-sheet-actions">
            {!isFault && <GlassButton ref={firstButton} size="sm" onClick={() => respond(false)}>Cancel</GlassButton>}
            <GlassButton ref={isFault ? firstButton : undefined} size="sm" destructive={request.destructive}
              variant={request.destructive ? "filled" : "tinted-filled"} onClick={() => respond(true)}>
              {request.confirmLabel || (isFault ? "Done" : "Confirm")}
            </GlassButton>
          </div>
        </div>
      </GlassSheet>}
    </dialog>
  );
}

/** Shows queued decisions one at a time. Mount once at the app root. */
export function FeedbackSheets() {
  const requests = useStore(decisionQueue);
  const next = useCallback(() => decisionQueue.set((items) => items.slice(1)), []);
  return requests[0] ? <DecisionSheet key={requests[0].id} request={requests[0]} onDone={next} /> : null;
}
