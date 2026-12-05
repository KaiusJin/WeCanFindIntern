import { GlassButton } from "@zakisheriff/liquid-glass";
import { useCallback, useEffect, useRef, useState } from "react";
import { emit } from "../../shared/events";
import { errorMessage, isAbort } from "../../shared/lib/http";
import { activeTab, useActiveTab, useTabEnter } from "../../shared/lib/navigation";
import { JobBoard, PostingSearch, postingId, type EmptyState, type Posting } from "../../shared/posting";
import { showToast } from "../../shared/ui/feedback";
import { BookmarkButton, refreshBookmarks } from "../applications";
import { loadSyncStatus, loadWaterlooJob, runSyncAction, searchWaterlooJobs, type SyncAction } from "./api";
import { SyncDialog, type SyncChoice } from "./components/SyncDialog";
import { WaterlooFilters } from "./components/WaterlooFilters";
import {
  boardLabel, boardOptions, emptyFilters, filterCount, filterParams, isBusy, isReady, statusView, transition,
  type SyncStatus, type TextFilter, type WaterlooFilters as Filters,
} from "./model";

const TAB = "tab-waterlooworks";
const PAGE_SIZE = "20";
const OFFLINE: SyncStatus = { status: "idle", browser_open: false };

export function WaterlooWorksPage() {
  const active = useActiveTab() === TAB;
  const [filters, setFilters] = useState<Filters>(emptyFilters);
  const [status, setStatus] = useState<SyncStatus | null>(null);
  const [postings, setPostings] = useState<Posting[]>([]);
  const [resultsVersion, setResultsVersion] = useState(0);
  const [tally, setTally] = useState("Loading…");
  const [resultsLabel, setResultsLabel] = useState("Show results");
  const [empty, setEmpty] = useState<EmptyState | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [paging, setPaging] = useState<{ cursor: string | null; hasMore: boolean }>({ cursor: null, hasMore: false });
  const [group, setGroup] = useState(0);
  const [dateError, setDateError] = useState<string>();
  const [choice, setChoice] = useState<SyncChoice>({ jobs: true, submitted: true });
  const latest = useRef({ filters, paging, status });
  latest.current = { filters, paging, status };
  const search = useRef<AbortController | null>(null);
  const loading = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const total = useRef(0);
  const dialog = useRef<HTMLDivElement>(null);
  const openDialogWhenReady = useRef(false);
  const queuedApplicationSync = useRef(false);

  /** A partly typed date reads as empty, so check the field itself. */
  const validDate = useCallback((reveal = false) => {
    const field = document.getElementById("ww-filter-posted-after") as HTMLInputElement | null;
    if (!field?.validity.badInput) {
      setDateError(undefined);
      return true;
    }
    setDateError("Enter a complete posting date.");
    if (reveal) {
      setGroup(2);
      requestAnimationFrame(() => field.focus());
    }
    return false;
  }, []);

  const load = useCallback(async ({ append = false } = {}) => {
    clearTimeout(timer.current);
    const { filters: current, paging: page } = latest.current;
    if (append && (loading.current || !page.hasMore || !page.cursor)) return;
    if (!validDate()) return;
    if (!append) search.current?.abort();
    loading.current = true;
    const params = filterParams(current);
    const filtered = params.size > 0;
    params.set("limit", PAGE_SIZE);
    if (append) {
      params.set("cursor", page.cursor!);
      setLoadingMore(true);
    } else {
      setPostings([]);
      setEmpty(null);
      setPaging({ cursor: null, hasMore: false });
      setTally("Searching…");
    }
    const controller = new AbortController();
    search.current = controller;
    try {
      const [result] = await Promise.all([
        searchWaterlooJobs(params, controller.signal),
        append ? null : refreshBookmarks().catch((error) => console.warn("WaterlooWorks bookmarks unavailable:", error)),
      ]);
      if (controller.signal.aborted) return;
      const items: Posting[] = result.items.map((job) => ({ kind: "waterlooworks", job }));
      setPostings((previous) => {
        if (!append) return items;
        const seen = new Set(previous.map(postingId));
        return [...previous, ...items.filter((posting) => !seen.has(postingId(posting)))];
      });
      if (!append) setResultsVersion((version) => version + 1);
      total.current = Number(result.total_count || 0);
      setPaging({ cursor: result.next_cursor ?? null, hasMore: Boolean(result.has_more && result.next_cursor) });
      const label = `${total.current.toLocaleString("en-US")} result${total.current === 1 ? "" : "s"}`;
      setTally(label);
      setResultsLabel(`Show ${label}`);
      if (!append && !items.length) {
        setEmpty(filtered
          ? { title: "No matching jobs", message: "Try a broader search term or remove a filter.", action: { label: "Clear search", run: () => clearSearch() } }
          : { title: "No imported postings yet", message: "Connect to WaterlooWorks and sync a job board to browse its postings here." });
      }
    } catch (error) {
      if (isAbort(error) || controller.signal.aborted) return;
      if (append) {
        showToast("Could not load more WaterlooWorks jobs. Try refreshing the list.", { variant: "error" });
      } else {
        setTally("Unavailable");
        setResultsLabel("Show results");
        setEmpty({ title: "Job feed unavailable", message: "Try reloading the WaterlooWorks postings.", action: { label: "Retry", run: () => void load() } });
      }
    } finally {
      if (!controller.signal.aborted) {
        loading.current = false;
        setLoadingMore(false);
      }
    }
  }, [validDate]);

  const loadSoon = useCallback((delay = 0) => {
    clearTimeout(timer.current);
    timer.current = setTimeout(() => void load(), delay);
  }, [load]);

  function openDialog() {
    const element = dialog.current;
    const current = latest.current.status;
    if (!element || element.matches(":popover-open") || !current || !isReady(current)) return;
    (element.showPopover as (options?: { source?: HTMLElement }) => void)({ source: document.getElementById("ww-launch") ?? undefined });
  }

  // Applies a status from a poll or an action, and follows up on runs that just finished.
  const applyStatus = useRef<(next: SyncStatus) => void>(() => {});
  applyStatus.current = (next: SyncStatus) => {
    const previous = latest.current.status?.status ?? "idle";
    latest.current.status = next;
    setStatus(next);
    const changed = transition(previous, next.status);
    if (changed.applicationsSynced) {
      void load();
      emit("applications:changed");
    }
    if (changed.jobsCollected) {
      void load();
      if (queuedApplicationSync.current) {
        queuedApplicationSync.current = false;
        void runAction("applications/sync");
      }
    } else if (changed.collectFailed) {
      queuedApplicationSync.current = false;
    }
    if (openDialogWhenReady.current && isReady(next)) {
      openDialogWhenReady.current = false;
      queueMicrotask(openDialog);
    }
  };

  async function refreshStatus() {
    try {
      applyStatus.current(await loadSyncStatus());
    } catch (error) {
      latest.current.status = OFFLINE;
      setStatus(OFFLINE);
      dialog.current?.hidePopover();
      console.error("WaterlooWorks status error:", error);
    }
  }

  async function runAction(action: SyncAction): Promise<SyncStatus | null> {
    try {
      const next = await runSyncAction(action);
      applyStatus.current(next);
      return next;
    } catch (error) {
      showToast(errorMessage(error, "Could not complete the WaterlooWorks action."), { variant: "error" });
      return null;
    }
  }

  async function launch() {
    if (status && isReady(status)) {
      openDialog();
      return;
    }
    openDialogWhenReady.current = true;
    if (!(await runAction("launch"))) openDialogWhenReady.current = false;
  }

  async function startSync() {
    if (!choice.jobs && !choice.submitted) return;
    dialog.current?.hidePopover();
    if (!choice.jobs) {
      await runAction("applications/sync");
      return;
    }
    queuedApplicationSync.current = choice.submitted;
    const result = await runAction("collect");
    if (!result) {
      queuedApplicationSync.current = false;
    } else if (choice.submitted && ["completed", "partial"].includes(result.status)) {
      queuedApplicationSync.current = false;
      await runAction("applications/sync");
    }
  }

  // Poll while the page has been opened: often while WaterlooWorks is open or busy, rarely otherwise.
  const polling = useRef(false);
  function startPolling() {
    if (polling.current) return;
    polling.current = true;
    const schedule = () => {
      const current = latest.current.status;
      const delay = current && (isBusy(current) || current.browser_open) ? 2000 : 10000;
      pollTimer.current = setTimeout(() => {
        if (activeTab.get() === TAB) void refreshStatus();
        schedule();
      }, delay);
    };
    schedule();
  }
  const pollTimer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => {
    clearTimeout(pollTimer.current);
    clearTimeout(timer.current);
  }, []);

  useTabEnter(TAB, () => {
    startPolling();
    void refreshStatus();
    void load();
  });

  function update(patch: Partial<Filters>, delay?: number) {
    setFilters((current) => ({ ...current, ...patch }));
    if (delay !== undefined) loadSoon(delay);
  }

  function resetFilters() {
    setFilters((current) => ({ ...emptyFilters(), query: current.query, location: current.location }));
    setDateError(undefined);
    loadSoon();
  }

  function clearSearch() {
    setFilters(emptyFilters());
    setDateError(undefined);
    loadSoon();
  }

  function showResults() {
    if (!validDate(true)) return;
    void load();
    document.getElementById("ww-job-filters-sheet")?.hidePopover();
  }

  const view = status ? statusView(status) : null;
  const count = filterCount(filters);
  const filtered = filterParams(filters).size > 0;
  return (
    <>
      <JobBoard kind="waterlooworks" active={active}
        heading={<div id="ww-connection-control">
          <GlassButton id="ww-launch" type="button" size="sm" disabled={view?.launchDisabled} onClick={() => void launch()}>
            <span id="ww-launch-label">{view?.launch ?? "Log into WaterlooWorks ↗"}</span>
          </GlassButton>
        </div>}
        search={<PostingSearch waterlooWorks query={filters.query} onQueryChange={(query) => update({ query })}
          location={filters.location} onLocationChange={(location) => update({ location })}
          filterLabel={count ? `Filters (${count})` : "Filters"} onSubmit={() => void load()} />}
        title={filtered ? "Search results" : "Latest jobs"} tally={tally} onReset={filtered ? clearSearch : undefined}
        postings={postings} resultsVersion={resultsVersion} empty={empty} loadingMore={loadingMore}
        ended={!paging.hasMore && postings.length > 0 && tally !== "Searching…"}
        canLoadMore={paging.hasMore && Boolean(paging.cursor) && !loading.current} onLoadMore={() => void load({ append: true })}
        onRefresh={() => { void refreshStatus(); void load(); }}
        loadDetail={async (id, signal) => ({ kind: "waterlooworks", job: await loadWaterlooJob(id, signal) })}
        bookmark={(id) => <BookmarkButton kind="waterlooworks" id={id} />}
        meta={<span id="ww-jobs-updated-at" className="last-updated-text" title={view?.jobsUpdatedTitle ?? "Last WaterlooWorks job sync time"}>
          {view?.jobsUpdated ?? "Not updated yet"}
        </span>} />
      <WaterlooFilters filters={filters} boardOptions={boardOptions(status)} boardLabel={(value) => boardLabel(status, value)}
        dateError={dateError} group={group} onGroupChange={setGroup}
        onList={(key, values) => update({ [key]: values }, 150)}
        onText={(key: TextFilter, value) => { update({ [key]: value }, 300); if (key === "postedAfter") setDateError(undefined); }}
        onCategory={(category) => update({ category }, 150)}
        onReset={resetFilters} onShowResults={showResults} resultsLabel={resultsLabel} />
      <SyncDialog ref={dialog} status={status} choice={choice} onChoiceChange={setChoice} onStart={() => void startSync()} />
    </>
  );
}
