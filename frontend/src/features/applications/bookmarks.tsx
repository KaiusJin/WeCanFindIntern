// Saved jobs: a bookmark puts a posting in the tracker at the Interested stage.
import { useState } from "react";
import { emit } from "../../shared/events";
import { errorMessage } from "../../shared/lib/http";
import { createStore, useStore, type Store } from "../../shared/lib/store";
import { announceStatus, confirmDecision, showToast } from "../../shared/ui/feedback";
import { addBookmark, loadPublicBookmarks, loadWaterlooWorksBookmarks, removeBookmark } from "./api";
import { stageLabel } from "./contract";

export type BookmarkKind = "public" | "waterlooworks";
type Bookmark = { application_id: string; stage: string };

export const bookmarks: Record<BookmarkKind, Store<Map<string, Bookmark>>> = {
  public: createStore(new Map()),
  waterlooworks: createStore(new Map()),
};

/** Reload both bookmark sets; a failure leaves the previous ones in place. */
export async function refreshBookmarks(): Promise<void> {
  const [publicItems, waterlooItems] = await Promise.allSettled([loadPublicBookmarks(), loadWaterlooWorksBookmarks()]);
  if (publicItems.status === "fulfilled") bookmarks.public.set(new Map(publicItems.value.map((item) => [item.job_id, item])));
  if (waterlooItems.status === "fulfilled") bookmarks.waterlooworks.set(new Map(waterlooItems.value.map((item) => [item.external_job_id, item])));
}

const OUTLINE = <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />;

/** Save a posting to Interested, remove it again, or open it in the tracker once it has moved on. */
export function BookmarkButton({ kind, id }: { kind: BookmarkKind; id: string }) {
  const saved = useStore(bookmarks[kind]).get(id);
  const [busy, setBusy] = useState(false);
  const title = !saved
    ? "Save to Interested"
    : saved.stage === "interested" ? "Saved to Interested · Click to remove" : `${stageLabel(saved.stage)} in Tracker · Click to view`;

  async function toggle() {
    const store = bookmarks[kind];
    const existing = store.get().get(id);
    if (existing && existing.stage !== "interested") {
      emit("applications:open", { applicationId: existing.application_id });
      return;
    }
    if (existing) {
      const remove = await confirmDecision({
        title: "Remove from Interested?",
        message: "This will delete the application and its activity from your tracker.",
        confirmLabel: "Remove application",
        destructive: true,
      });
      if (!remove) return;
    }
    setBusy(true);
    try {
      const next = new Map(store.get());
      if (!existing) {
        const app = await addBookmark(kind, id);
        next.set(id, { application_id: app.id, stage: app.stage });
        announceStatus("Saved to Interested.");
      } else {
        await removeBookmark(kind, id);
        next.delete(id);
        announceStatus("Removed from Interested.");
      }
      store.set(next);
      emit("applications:changed");
    } catch (error) {
      showToast(errorMessage(error, "Could not update this bookmark."), { variant: "error" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <button type="button" className={`${kind === "public" ? "job-bookmark-btn" : "ww-bookmark-btn"} control-glass${saved ? " saved" : ""}`}
      aria-pressed={Boolean(saved)} title={title} aria-label={title} disabled={busy}
      onClick={(event) => { event.stopPropagation(); void toggle(); }}>
      <svg width="15" height="15" viewBox="0 0 24 24" fill={saved ? "currentColor" : "none"} stroke="currentColor" strokeWidth="2"
        strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{OUTLINE}</svg>
    </button>
  );
}
