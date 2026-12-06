// The job board layout shared by public jobs and WaterlooWorks: a searchable list
// beside a reading pane, with a draggable divider between them.
import { GlassButton } from "@zakisheriff/liquid-glass";
import { useCallback, useEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";
import { emit, type CareerTarget } from "../events";
import { useInfiniteScroll } from "../hooks/useInfiniteScroll";
import { showToast } from "../ui/feedback";
import { Icon } from "../ui/Icon";
import { JobCard } from "./JobCard";
import { JobDetail } from "./JobDetail";
import { activeJobContext } from "./context";
import { jobContext, postingId, type Posting } from "./model";

export type EmptyState = { title: string; message: string; action?: { label: string; run: () => void } };
export type ActiveFilterChip = { id: string; label: string; onRemove: () => void };

type Props = {
  kind: Posting["kind"];
  /** Whether the board's tab is showing. */
  active: boolean;
  heading: ReactNode;
  search: ReactNode;
  activeFilters?: ActiveFilterChip[];
  sortControl?: ReactNode;
  title: string;
  tally: string;
  onReset?: () => void;
  postings: Posting[];
  /** Changes whenever the results are replaced (not appended). */
  resultsVersion: number;
  empty: EmptyState | null;
  loadingMore: boolean;
  ended: boolean;
  canLoadMore: boolean;
  onLoadMore: () => void;
  /** Sync details shown before the refresh button. */
  meta: ReactNode;
  onRefresh: () => void;
  loadDetail: (id: string, signal: AbortSignal) => Promise<Posting>;
  bookmark: (id: string) => ReactNode;
};

const SPLIT = { min: 26, max: 55, initial: 34 };

export function JobBoard(props: Props) {
  const { kind, active, postings, resultsVersion } = props;
  const prefix = kind === "waterlooworks" ? "ww-" : "";
  const detailId = kind === "waterlooworks" ? "ww-job-detail" : "public-job-detail";
  const paneId = `${detailId}-pane`;
  const workspace = useRef<HTMLElement>(null);
  const scrollRoot = useRef<HTMLDivElement>(null);
  const sentinel = useRef<HTMLDivElement>(null);
  const pane = useRef<HTMLElement>(null);
  const request = useRef<AbortController | null>(null);
  const collapsed = useRef(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<Posting | null>(null);
  const [split, setSplit] = useState(SPLIT.initial);
  const [showTop, setShowTop] = useState(false);

  const close = useCallback((userInitiated = true) => {
    request.current?.abort();
    if (userInitiated) collapsed.current = true;
    setSelectedId((current) => {
      if (userInitiated && current) {
        requestAnimationFrame(() => document.querySelector<HTMLElement>(`#${prefix}job-list .job-card[data-id="${CSS.escape(current)}"] .job-title-button`)?.focus({ preventScroll: true }));
      }
      return null;
    });
    setDetail(null);
  }, [prefix]);

  const open = useCallback(async (id: string, focus = true) => {
    if (focus) collapsed.current = false;
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setSelectedId(id);
    setDetail(null);
    if (pane.current) pane.current.scrollTop = 0;
    if (focus) requestAnimationFrame(() => pane.current?.querySelector<HTMLElement>(".job-detail-pane-close")?.focus({ preventScroll: true }));
    try {
      const posting = await props.loadDetail(id, controller.signal);
      if (!controller.signal.aborted) {
        setDetail(posting);
        activeJobContext.set(jobContext(posting));
      }
    } catch {
      if (controller.signal.aborted) return;
      close(false);
      showToast(kind === "waterlooworks" ? "WaterlooWorks job details unavailable" : "Job details unavailable", { variant: "error" });
    }
  }, [props.loadDetail, close, kind]);

  // New results: start at the top and drop a selection that left the list. Then, unless the
  // reader was closed by hand, preview the first job.
  const seenVersion = useRef(resultsVersion);
  useEffect(() => {
    let selection = selectedId;
    if (seenVersion.current !== resultsVersion) {
      seenVersion.current = resultsVersion;
      scrollRoot.current?.scrollTo({ top: 0, behavior: "instant" });
      if (selection && !postings.some((posting) => postingId(posting) === selection)) {
        close(false);
        selection = null;
      }
    }
    if (!active || collapsed.current || selection || !postings.length || matchMedia("(max-width: 680px)").matches) return;
    void open(postingId(postings[0]), false);
  }, [resultsVersion, active, postings.length]);

  // Escape closes the reader, unless a dialog or menu above it should handle the key.
  useEffect(() => {
    if (!active || !selectedId) return;
    function onKey(event: globalThis.KeyboardEvent) {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      if (document.querySelector('dialog:modal, [popover="auto"]:popover-open')) return;
      if (pane.current?.querySelector('.posting-menu [aria-expanded="true"]')) return;
      close();
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [active, selectedId, close]);

  useInfiniteScroll({ sentinel, root: scrollRoot, enabled: props.canLoadMore, loadMore: props.onLoadMore });

  function resizeTo(percent: number) {
    setSplit(Math.round(Math.min(SPLIT.max, Math.max(SPLIT.min, percent))));
  }

  function onDividerKey(event: KeyboardEvent<HTMLDivElement>) {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    if (event.key === "Home") resizeTo(SPLIT.min);
    else if (event.key === "End") resizeTo(SPLIT.max);
    else resizeTo(split + (event.key === "ArrowRight" ? 2 : -2));
  }

  function sendTo(posting: Posting, target: CareerTarget) {
    // Close the originating reader before moving focus into the destination.
    close();
    emit("job:send-to", { target, job: jobContext(posting) });
  }

  const handleCardOpen = useCallback((id: string) => {
    void open(id);
  }, [open]);

  const isOpen = selectedId !== null;
  const waterloo = kind === "waterlooworks";
  return (
    <section ref={workspace} className="posting-workspace discovery-workspace" style={{ "--list-width": `${split}%` } as CSSProperties}>
      <section className="results-panel" aria-label="Job index">
        <header className="posting-index-head">
          <div className="posting-view-heading">{props.heading}</div>
        </header>
        <div ref={scrollRoot} id={waterloo ? "ww-jobs-scroll-content" : undefined} className="results-scroll-content"
          onScroll={(event) => setShowTop(event.currentTarget.scrollTop >= 500)}>
          {props.search}
          {props.activeFilters && props.activeFilters.length > 0 && (
            <div className="active-filter-chips" role="list" aria-label="Active filters">
              {props.activeFilters.map((chip) => (
                <span key={chip.id} className="active-filter-chip" role="listitem">
                  <span>{chip.label}</span>
                  <button type="button" className="active-filter-chip-remove" aria-label={`Remove ${chip.label} filter`} onClick={chip.onRemove}>
                    <Icon name="close" />
                  </button>
                </span>
              ))}
            </div>
          )}
          <div className="results-toolbar">
            <div className="results-toolbar-main">
              <h2 id={`${prefix}results-title`}>{props.title}</h2>
              <span id={waterloo ? "ww-jobs-total" : "result-status"} className="result-tally" role="status">{props.tally}</span>
            </div>
            <div className="results-toolbar-actions">
              <GlassButton id={`${prefix}reset-job-search`} className="discovery-reset" size="sm" variant="clear" type="button"
                hidden={!props.onReset} onClick={props.onReset}>Clear search</GlassButton>
              {props.sortControl}
            </div>
          </div>
          <div id={`${prefix}job-list`} className="job-list">
            {postings.map((posting) => {
              const id = postingId(posting);
              return <JobCard key={id} posting={posting} selected={id === selectedId} paneId={paneId} bookmark={props.bookmark(id)}
                onOpen={handleCardOpen} />;
            })}
          </div>
          <div id={`${prefix}empty-state`} className="empty-state" hidden={!props.empty}>
            <div className="empty-icon"><Icon name="search" /></div>
            <h3>{props.empty?.title}</h3>
            <p>{props.empty?.message}</p>
            <GlassButton id={`${prefix}jobs-empty-action`} size="sm" type="button" hidden={!props.empty?.action} onClick={props.empty?.action?.run}>
              {props.empty?.action?.label}
            </GlassButton>
          </div>
          <div ref={sentinel} id={`${prefix}infinite-scroll-sentinel`} className="infinite-scroll-sentinel">
            <div id={`${prefix}loading-indicator`} className="loading-indicator" hidden={!props.loadingMore}>
              <div className="spinner" />
              <span>Loading more opportunities…</span>
            </div>
            <div id={`${prefix}end-of-results`} className="end-of-results" hidden={!props.ended}><span>End of results</span></div>
          </div>
        </div>
        <div className="results-meta">
          <GlassButton id={`${prefix}back-to-top`} className="posting-to-top" size="sm" type="button" aria-controls={`${prefix}job-list`}
            aria-label="Back to top of job list" title="Back to top of job list" hidden={!showTop}
            onClick={() => scrollRoot.current?.scrollTo({ top: 0, behavior: "smooth" })}>
            <Icon name="chevron-right" /> Top
          </GlassButton>
          {props.meta}
          <GlassButton id={`${prefix}refresh`} className="posting-refresh" size="sm" variant="clear" type="button" title="Refresh jobs"
            aria-label="Refresh jobs" icon={<Icon name="refresh" />} onClick={props.onRefresh} />
        </div>
      </section>
      <div className="discovery-divider" role="separator" aria-label="Resize job list" aria-controls={paneId} aria-valuemin={SPLIT.min}
        aria-valuemax={SPLIT.max} aria-valuenow={split} aria-orientation="vertical" tabIndex={0} onKeyDown={onDividerKey}
        onPointerDown={(event) => { if (event.button === 0) event.currentTarget.setPointerCapture(event.pointerId); }}
        onPointerMove={(event) => {
          if (!event.currentTarget.hasPointerCapture(event.pointerId) || !workspace.current) return;
          const rect = workspace.current.getBoundingClientRect();
          resizeTo((100 * (event.clientX - rect.left)) / rect.width);
        }} />
      <aside ref={pane} id={paneId} className={`job-detail-pane${isOpen ? " open has-selection" : ""}`}
        aria-label={waterloo ? "Selected WaterlooWorks job" : "Selected public job"} aria-hidden={!isOpen} data-selected-id={selectedId ?? undefined}>
        <div className="job-detail-pane-toolbar">
          <GlassButton id={`close-${detailId}`} className="job-detail-pane-close" size="sm" type="button" aria-label="Close job details" onClick={() => close()}>
            <Icon name="chevron-right" /> Show full list
          </GlassButton>
        </div>
        <div id={detailId} className="job-detail-content">
          {isOpen && !detail && <p className="loading-detail" role="status">Loading job details…</p>}
          {detail && <JobDetail posting={detail} bookmark={props.bookmark(postingId(detail))} onSendTo={(target) => sendTo(detail, target)} />}
        </div>
      </aside>
    </section>
  );
}
