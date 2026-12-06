import { useCallback, useEffect, useRef, useState } from "react";
import { formatRelativeTime } from "../../shared/lib/format";
import { errorMessage, isAbort } from "../../shared/lib/http";
import { useActiveTab } from "../../shared/lib/navigation";
import { useStore } from "../../shared/lib/store";
import { JobBoard, PostingSearch, postingId, type ActiveFilterChip, type EmptyState, type Posting } from "../../shared/posting";
import { SelectMenu } from "../../shared/ui/SelectMenu";
import { showToast } from "../../shared/ui/feedback";
import { BookmarkButton, refreshBookmarks } from "../applications";
import { loadFacets, loadJob, searchJobs } from "./api";
import { PublicFilters } from "./components/PublicFilters";
import { ViewControl } from "./components/ViewControl";
import {
  PUBLIC_SORTS, emptyFilters, facetLabel, filterCount, filterParams, payErrors,
  type FacetKey, type Facets, type JobFilters, type PublicSort,
} from "./model";
import { notifyPublicJobsUpdated, regionRequest } from "./store";
import { useDesktopJobSync } from "./useDesktopJobSync";

const PAGE_SIZE = "20";

export function PublicJobsPage() {
  const active = useActiveTab() === "tab-jobs";
  const [filters, setFilters] = useState<JobFilters>(emptyFilters);
  const [facets, setFacets] = useState<Facets | null>(null);
  const [postings, setPostings] = useState<Posting[]>([]);
  const [resultsVersion, setResultsVersion] = useState(0);
  const [tally, setTally] = useState("Loading…");
  const [resultsLabel, setResultsLabel] = useState("Show results");
  const [empty, setEmpty] = useState<EmptyState | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [paging, setPaging] = useState<{ cursor: string | null; hasMore: boolean }>({ cursor: null, hasMore: false });
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);
  const [group, setGroup] = useState(0);
  const [errors, setErrors] = useState<{ min?: string; max?: string }>({});
  const latest = useRef({ filters, paging });
  latest.current = { filters, paging };
  const search = useRef<AbortController | null>(null);
  const loading = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const total = useRef(0);

  /** Check the pay range; with `reveal`, open the Pay group and focus the first problem. */
  const validPay = useCallback((reveal = false) => {
    const { hourlyMin, hourlyMax } = latest.current.filters;
    const found = payErrors(hourlyMin, hourlyMax);
    setErrors(found);
    const first = found.min ? "hourly-min" : found.max ? "hourly-max" : null;
    if (first && reveal) {
      const sheet = document.getElementById("job-filters-sheet");
      if (sheet && !sheet.matches(":popover-open")) sheet.showPopover();
      setGroup(2);
      requestAnimationFrame(() => document.getElementById(first)?.focus());
    }
    return !first;
  }, []);

  const load = useCallback(async ({ append = false } = {}) => {
    clearTimeout(timer.current);
    if (!validPay()) return;
    const { filters: current, paging: page } = latest.current;
    if (append && (loading.current || !page.hasMore || !page.cursor)) return;
    if (!append) search.current?.abort();
    loading.current = true;
    const params = filterParams(current);
    const filtered = filterCount(params) > 0 || params.has("query");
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
        searchJobs(params, controller.signal),
        append ? null : refreshBookmarks().catch((error) => console.warn("Tracker bookmarks unavailable:", error)),
      ]);
      if (controller.signal.aborted) return;
      const items: Posting[] = result.items.map((job) => ({ kind: "public", job }));
      let count = items.length;
      setPostings((previous) => {
        if (!append) return items;
        const seen = new Set(previous.map(postingId));
        const added = items.filter((posting) => !seen.has(postingId(posting)));
        count = added.length;
        return [...previous, ...added];
      });
      if (!append) {
        total.current = typeof result.total_count === "number" ? result.total_count : count;
        setResultsVersion((version) => version + 1);
      }
      setPaging({ cursor: result.next_cursor ?? null, hasMore: Boolean(result.has_more) });
      if (result.last_updated_at) setLastUpdated(result.last_updated_at);
      const label = `${total.current.toLocaleString("en-US")} result${total.current === 1 ? "" : "s"}`;
      setTally(label);
      setResultsLabel(`Show ${label}`);
      if (!append && !items.length) {
        setEmpty(filtered
          ? { title: "No matching jobs", message: "Try a broader search term or remove a filter.", action: { label: "Clear search", run: () => clearSearch() } }
          : { title: "No public jobs yet", message: "New postings will appear here after the next job sync." });
      }
    } catch (error) {
      if (isAbort(error) || controller.signal.aborted) return;
      if (append) {
        showToast("Could not load more jobs. Try refreshing the list.", { variant: "error" });
      } else {
        setTally("Unavailable");
        setResultsLabel("Show results");
        const isSemantic = latest.current.filters.semantic && Boolean(latest.current.filters.query.trim());
        setEmpty(isSemantic
          ? {
            title: "Semantic search unavailable",
            message: errorMessage(error, "Embeddings are not configured or still building."),
            action: { label: "Use keyword search", run: () => update({ semantic: false }, 0) },
          }
          : { title: "Job feed unavailable", message: "The job service could not be reached. Try reloading the feed.", action: { label: "Retry", run: () => void load() } });
      }
    } finally {
      if (!controller.signal.aborted) {
        loading.current = false;
        setLoadingMore(false);
      }
    }
  }, [validPay]);

  /** Load after the state change being made has rendered. */
  const loadSoon = useCallback((delay = 0) => {
    clearTimeout(timer.current);
    timer.current = setTimeout(() => void load(), delay);
  }, [load]);

  const refreshFacets = useCallback(async (location?: { country?: string[]; region?: string[] }) => {
    try {
      const loaded = await loadFacets(location);
      setFacets(loaded);
      if (loaded.last_updated_at) setLastUpdated(loaded.last_updated_at);
    } catch {
      // The results stay usable while facets are unavailable.
    }
  }, []);

  useEffect(() => {
    void refreshFacets();
    // A region picked on the map before this page first opened loads through the effect below.
    if (!regionRequest.get()) void load();
    return () => clearTimeout(timer.current);
  }, []);

  const countryKey = filters.facets.country.join("|");
  const regionKey = filters.facets.region.join("|");
  const mountedFacets = useRef(false);
  useEffect(() => {
    if (!mountedFacets.current) {
      mountedFacets.current = true;
      return;
    }
    void refreshFacets({ country: filters.facets.country, region: filters.facets.region });
  }, [countryKey, regionKey, refreshFacets]);

  // A region picked on the map replaces the location filters.
  const region = useStore(regionRequest);
  useEffect(() => {
    if (!region) return;
    setFilters((current) => ({
      ...current,
      location: "",
      facets: { ...current.facets, country: [region.country], region: [`${region.region},${region.country}`], city: [] },
    }));
    loadSoon();
  }, [region]);

  const sync = useDesktopJobSync({
    onFinished: () => {
      notifyPublicJobsUpdated();
      const current = latest.current.filters.facets;
      void refreshFacets({ country: current.country, region: current.region });
      void load();
    },
    onFailed: (message) => showToast(message, { title: "Could not sync public jobs", variant: "error" }),
  });

  function updateFacet(key: FacetKey, values: string[]) {
    setFilters((current) => {
      const nextFacets = { ...current.facets, [key]: values };
      if (key === "country") {
        if (values.length > 0) {
          const allowed = new Set(values.map((item) => item.toUpperCase()));
          nextFacets.region = current.facets.region.filter((item) => {
            const countryPart = item.split(",")[1]?.trim().toUpperCase();
            return !countryPart || allowed.has(countryPart);
          });
        }
        nextFacets.city = [];
      } else if (key === "region") {
        nextFacets.city = [];
      }
      return { ...current, facets: nextFacets };
    });
    loadSoon(150);
  }

  function update(patch: Partial<JobFilters>, delay?: number) {
    setFilters((current) => ({ ...current, ...patch }));
    if (delay !== undefined) loadSoon(delay);
  }

  function resetFilters() {
    setFilters((current) => ({ ...emptyFilters(), query: current.query, sort: current.sort, semantic: current.semantic }));
    setErrors({});
    loadSoon();
  }

  function clearSearch() {
    setFilters((current) => ({ ...emptyFilters(), sort: current.sort === "relevance" ? "newest" : current.sort, semantic: current.semantic }));
    setErrors({});
    loadSoon();
  }

  function showResults() {
    if (!validPay(true)) return;
    void load();
    document.getElementById("job-filters-sheet")?.hidePopover();
  }

  const params = filterParams(filters);
  const count = filterCount(params);
  const filtered = count > 0 || params.has("query");
  const activeFilters: ActiveFilterChip[] = [];
  if (filters.location.trim()) {
    activeFilters.push({ id: "location", label: `Location: ${filters.location.trim()}`, onRemove: () => update({ location: "" }, 0) });
  }
  for (const key of Object.keys(filters.facets) as FacetKey[]) {
    for (const value of filters.facets[key]) {
      activeFilters.push({
        id: `${key}:${value}`,
        label: facetLabel(key, value),
        onRemove: () => updateFacet(key, filters.facets[key].filter((item) => item !== value)),
      });
    }
  }
  if (filters.hasSalary) {
    activeFilters.push({ id: "has-salary", label: "With salary", onRemove: () => update({ hasSalary: false }, 0) });
  }
  if (filters.hourlyMin.trim() !== "" || filters.hourlyMax.trim() !== "") {
    const minText = filters.hourlyMin.trim();
    const maxText = filters.hourlyMax.trim();
    const payText = minText && maxText ? `$${minText}–$${maxText}/hr` : minText ? `≥ $${minText}/hr` : `≤ $${maxText}/hr`;
    activeFilters.push({
      id: "hourly-pay",
      label: payText,
      onRemove: () => { setErrors({}); update({ hourlyMin: "", hourlyMax: "" }, 0); },
    });
  }
  return (
    <>
      <JobBoard kind="public" active={active} heading={<><h1>Public Jobs</h1><ViewControl view="list" /></>}
        search={<PostingSearch query={filters.query} onQueryChange={(query) => update({ query })}
          semantic={filters.semantic} onSemanticChange={(semantic) => update({ semantic }, filters.query.trim() ? 0 : undefined)}
          filterLabel={count ? `Filters (${count})` : "Filters"}
          onSubmit={() => { if (validPay(true)) void load(); }} />}
        activeFilters={activeFilters}
        sortControl={<span className="posting-sort-menu">
          <SelectMenu label="Sort jobs" align="end" width={168} choices={PUBLIC_SORTS}
            value={filters.sort === "relevance" && !filters.query.trim() ? "newest" : filters.sort}
            hideChoice={(choice) => choice.value === "relevance" && !filters.query.trim()}
            onChange={(sort) => update({ sort: sort as PublicSort }, 0)} />
        </span>}
        title={filtered ? "Search results" : "Latest jobs"} tally={tally} onReset={filtered ? clearSearch : undefined}
        postings={postings} resultsVersion={resultsVersion} empty={empty} loadingMore={loadingMore}
        ended={!paging.hasMore && postings.length > 0 && tally !== "Searching…"}
        canLoadMore={paging.hasMore && Boolean(paging.cursor) && !loading.current} onLoadMore={() => void load({ append: true })}
        onRefresh={() => void load()}
        loadDetail={async (id, signal) => ({ kind: "public", job: await loadJob(id, signal) })}
        bookmark={(id) => <BookmarkButton kind="public" id={id} />}
        meta={<>
          <span id="job-sync-status-text" className="job-sync-status-text" role="status" hidden={!sync || sync.hidden}
            data-state={sync?.state} title={sync?.title || sync?.text}>{sync?.text}</span>
          <span id="job-sync-status-separator" className="meta-dot desktop-only-meta" aria-hidden="true">·</span>
          <span id="last-updated-text" className="last-updated-text"
            title={lastUpdated ? `Last automated job sync: ${new Date(lastUpdated).toLocaleString()}` : "Last automated job sync time"}>
            {lastUpdated ? `Updated ${formatRelativeTime(lastUpdated)}` : "Latest sync unavailable"}
          </span>
        </>} />
      <PublicFilters filters={filters} facets={facets} payErrors={errors} group={group} onGroupChange={setGroup}
        onFacet={updateFacet}
        onLocation={(location) => update({ location }, 280)}
        onSalary={(hasSalary) => update({ hasSalary }, 150)}
        onPay={(hourlyMin, hourlyMax) => { update({ hourlyMin, hourlyMax }, 250); setErrors({}); }}
        onReset={resetFilters} onShowResults={showResults} resultsLabel={resultsLabel} />
    </>
  );
}
