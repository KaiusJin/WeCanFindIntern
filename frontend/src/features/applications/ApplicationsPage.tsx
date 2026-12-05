import { GlassButton, GlassCard, GlassInput } from "@zakisheriff/liquid-glass";
import { useCallback, useEffect, useRef, useState } from "react";
import { useAppEvent } from "../../shared/hooks/useEvent";
import { useDebouncedCallback } from "../../shared/hooks/useDebounced";
import { formatRelativeTime } from "../../shared/lib/format";
import { errorMessage } from "../../shared/lib/http";
import { useTabEnter } from "../../shared/lib/navigation";
import { useStore } from "../../shared/lib/store";
import { announceStatus, confirmDecision, showToast } from "../../shared/ui/feedback";
import { handleGlassMenuKey } from "../../shared/ui/glass-menu-keyboard";
import { Icon } from "../../shared/ui/Icon";
import { SelectMenu } from "../../shared/ui/SelectMenu";
import { bulkDelete, bulkUpdate, exportUrl, getApplication, listApplications, updateApplication, type Filters } from "./api";
import { refreshBookmarks } from "./bookmarks";
import { ApplicationForm } from "./components/ApplicationForm";
import { ApplicationRecord, type ApplicationRecordHandle } from "./components/ApplicationRecord";
import { ApplicationChoice } from "./components/RecordFields";
import { loadContract, useContract } from "./contract";
import { dateIso, SORTS, STAGE_FILTERS, toDateInput, type Application, type Stats } from "./model";
import { openRequest } from "./store";

const FILTER_KEY = "wecan_tracker_filters_v2";
const PAGE_SIZES = ["25", "50", "100"].map((value) => ({ value, label: value }));

function restoredFilters() {
  let stored: { query?: string; stage?: string; sort?: string; direction?: string } = {};
  try {
    stored = JSON.parse(localStorage.getItem(FILTER_KEY) || "{}");
  } catch {
    stored = {};
  }
  const url = new URL(location.href);
  const sort = url.searchParams.get("tsort") ?? `${stored.sort || "updated"}:${stored.direction || "desc"}`;
  return {
    query: url.searchParams.get("tq") ?? stored.query ?? "",
    stage: url.searchParams.get("tstage") ?? stored.stage ?? "",
    sort: SORTS.some((option) => option.value === sort) ? sort : SORTS[0].value,
  };
}

/** Remember the filters and mirror them in the address, as the legacy tracker did. */
function rememberFilters(filters: Filters) {
  localStorage.setItem(FILTER_KEY, JSON.stringify(filters));
  const url = new URL(location.href);
  ["tq", "tstage", "tsort"].forEach((key) => url.searchParams.delete(key));
  if (filters.query) url.searchParams.set("tq", filters.query);
  if (filters.stage) url.searchParams.set("tstage", filters.stage);
  if (`${filters.sort}:${filters.direction}` !== "updated:desc") url.searchParams.set("tsort", `${filters.sort}:${filters.direction}`);
  history.replaceState(history.state, "", url);
}

export function ApplicationsPage() {
  const initial = useState(restoredFilters)[0];
  const { stages, sourceLabel } = useContract();
  const [query, setQuery] = useState(initial.query);
  const [appliedQuery, setAppliedQuery] = useState(initial.query);
  const [stage, setStage] = useState(initial.stage);
  const [sort, setSort] = useState(initial.sort);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [reload, setReload] = useState(0);
  const [items, setItems] = useState<Application[]>([]);
  const [stats, setStats] = useState<Stats>({});
  const [totalPages, setTotalPages] = useState(0);
  const [loading, setLoading] = useState(false);
  const [summary, setSummary] = useState("");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [openApp, setOpenApp] = useState<Application | null>(null);
  const record = useRef<ApplicationRecordHandle>(null);
  const version = useRef(0);
  const opening = useRef(0);
  const searchInput = useRef<HTMLInputElement>(null);

  const [sortKey, direction] = sort.split(":");
  const filters: Filters = { query: appliedQuery.trim(), stage, sort: sortKey, direction };
  const latest = useRef({ filters, page, pageSize });
  latest.current = { filters, page, pageSize };

  const load = useCallback(async () => {
    const requested = ++version.current;
    const { filters: current, page: currentPage, pageSize: size } = latest.current;
    setLoading(true);
    setSummary("Loading applications…");
    rememberFilters(current);
    try {
      const [data] = await Promise.all([listApplications(current, currentPage, size), refreshBookmarks()]);
      if (requested !== version.current) return;
      setItems(data.items || []);
      setStats(data.stats || {});
      setTotalPages(data.total_pages || 0);
      const start = data.total ? (currentPage - 1) * size + 1 : 0;
      const end = Math.min(currentPage * size, data.total || 0);
      setSummary(`${start}–${end} of ${(data.total || 0).toLocaleString()}`);
    } catch (error) {
      if (requested !== version.current) return;
      setSummary("Applications could not be loaded");
      console.error("Tracker fetch error:", error);
      showToast("Could not load applications. Try again.", { variant: "error" });
    } finally {
      if (requested === version.current) setLoading(false);
    }
  }, []);

  // A new view of the list starts with nothing selected.
  useEffect(() => {
    if (!reload) return;
    setSelected(new Set());
    void load();
  }, [reload, appliedQuery, stage, sort, page, pageSize, load]);

  useEffect(() => { void loadContract(); }, []);
  useTabEnter("tab-tracker", () => setReload((count) => count + 1));
  useAppEvent("applications:changed", () => void load());

  const applyQuery = useDebouncedCallback((value: string) => {
    setAppliedQuery(value);
    setPage(1);
  }, 250);

  const open = useCallback(async (id: string) => {
    const attempt = ++opening.current;
    let app = items.find((item) => item.id === id);
    if (!app) {
      try {
        app = await getApplication(id);
      } catch (error) {
        showToast(errorMessage(error, "Could not load this application."), { variant: "error" });
        return;
      }
    }
    if (attempt === opening.current) setOpenApp(app);
  }, [items]);

  const request = useStore(openRequest);
  useEffect(() => {
    if (request) void open(request.applicationId);
  }, [request]);

  function close() {
    const id = openApp?.id;
    opening.current++;
    setOpenApp(null);
    requestAnimationFrame(() => {
      const row = id ? document.querySelector<HTMLElement>(`.tracker-row[data-app-id="${CSS.escape(id)}"] .tracker-role-cell`) : null;
      (row || searchInput.current)?.focus({ preventScroll: true });
    });
  }

  async function updateRow(app: Application, changes: { stage?: string; applied_at?: string | null }) {
    try {
      await updateApplication(app.id, changes, "Could not update this application.");
      if (openApp?.id === app.id) record.current?.progressChanged(changes);
    } catch (error) {
      showToast(errorMessage(error, "Could not update this application."), { variant: "error" });
    }
    await load();
  }

  async function moveSelected(nextStage: string) {
    const ids = [...selected];
    if (!ids.length || !nextStage) return;
    try {
      await bulkUpdate(ids, { stage: nextStage });
    } catch (error) {
      showToast(errorMessage(error, "Could not update the selected applications."), { variant: "error" });
      return;
    }
    setSelected(new Set());
    if (openApp && ids.includes(openApp.id)) record.current?.progressChanged({ stage: nextStage });
    await load();
  }

  async function deleteSelected() {
    const ids = [...selected];
    if (!ids.length) return;
    const count = `${ids.length} application${ids.length === 1 ? "" : "s"}`;
    const confirmed = await confirmDecision({
      title: `Delete ${count}?`,
      message: "The selected records and their activity will be permanently deleted.",
      confirmLabel: `Delete ${count}`,
      destructive: true,
    });
    if (!confirmed) return;
    try {
      await bulkDelete(ids);
    } catch (error) {
      showToast(errorMessage(error, "Could not delete the selected applications."), { variant: "error" });
      return;
    }
    if (openApp && ids.includes(openApp.id)) close();
    setSelected(new Set());
    announceStatus(`Deleted ${count}.`);
    await load();
  }

  function toggle(id: string, checked: boolean) {
    setSelected((current) => {
      const next = new Set(current);
      if (checked) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  const pageSelected = items.length > 0 && items.every((app) => selected.has(app.id));
  const title = stage ? STAGE_FILTERS.find(([key]) => key === stage)?.[1] ?? "Applications" : "Applications";
  const openStage = (openApp && items.find((item) => item.id === openApp.id)?.stage) || openApp?.stage;

  return (
    <div className="pipeline-workspace">
      <section className="pipeline-records" aria-labelledby="tracker-ledger-title">
        <header className="pipeline-head">
          <div className="pipeline-title">
            <h1 id="tracker-ledger-title">{title}</h1>
            <div className="pipeline-response">
              <strong id="stat-rate">{stats.response_rate_percent || 0}%</strong>
              <span>Response rate</span>
            </div>
          </div>
          <div className="pipeline-actions" id="application-actions">
            <GlassButton id="tracker-export" size="sm" href={exportUrl(filters)} icon={<Icon name="document" />}>Export CSV</GlassButton>
            <GlassButton id="btn-open-custom-job" popoverTarget="custom-job-dialog" size="sm" variant="tinted-filled" tint="var(--accent)"
              icon={<Icon name="plus" />}>Add application</GlassButton>
          </div>
        </header>
        <aside className="pipeline-index" aria-label="Filter applications by stage">
          <div className="pipeline-stages">
            {STAGE_FILTERS.map(([key, label, stat]) => (
              <GlassButton key={key} size="sm" className={`pipeline-stage stage-${key}${stage === key ? " active" : ""}`} data-stat-stage={key}
                aria-pressed={stage === key} icon={key ? <i aria-hidden="true" /> : <Icon name="layers" />}
                onClick={() => { setStage(key); setPage(1); setReload((count) => count + 1); }}>
                <span data-stage-label="">{label}</span><strong id={`stat-${key || "total"}`}>{Number(stats[stat] || 0).toLocaleString()}</strong>
              </GlassButton>
            ))}
          </div>
        </aside>
        <div className="pipeline-content">
          <div className="applications-list-pane">
            <div className="tracker-control-panel">
              <GlassInput ref={searchInput} className="record-search" id="tracker-query" type="search" aria-label="Search applications"
                placeholder="Search records…" autoComplete="off" value={query}
                onChange={(event) => { setQuery(event.currentTarget.value); applyQuery(event.currentTarget.value); }} />
              <div className="tracker-head-actions" id="applications-sort-controls">
                <div className="tracker-sort-control" onKeyDown={handleGlassMenuKey}>
                  <SelectMenu label="Sort applications" choices={SORTS} className="tracker-sort-menu" align="end" value={sort}
                    onChange={(value) => { setSort(value); setPage(1); }} />
                </div>
              </div>
            </div>
            <div id="tracker-list-view" className="tracker-view-pane" aria-busy={loading}>
              <div className="tracker-table-wrap">
                <table className="tracker-table">
                  <thead>
                    <tr>
                      <th className="select-col">
                        <input id="tracker-select-page" type="checkbox" aria-label="Select page" checked={pageSelected}
                          onChange={(event) => { const checked = event.currentTarget.checked; items.forEach((app) => toggle(app.id, checked)); }} />
                      </th>
                      <th>Role &amp; company</th>
                      <th>Stage</th>
                      <th>Location / source</th>
                      <th>Applied</th>
                      <th>Updated</th>
                    </tr>
                  </thead>
                  <tbody id="tracker-table-body">
                    {items.map((app) => (
                      <tr key={app.id} className="tracker-row" data-app-id={app.id} aria-current={openApp?.id === app.id ? "true" : undefined}
                        onClick={(event) => { if (!(event.target as HTMLElement).closest("select, input")) void open(app.id); }}>
                        <td className="select-col">
                          <input className="tracker-row-check" type="checkbox" aria-label={`Select ${app.title}`} checked={selected.has(app.id)}
                            onChange={(event) => toggle(app.id, event.currentTarget.checked)} />
                        </td>
                        <td className="tracker-role">
                          <button className="tracker-role-cell" type="button" aria-controls="tracker-detail-drawer">
                            <strong>{app.title}</strong><span>{app.company_name}</span>
                          </button>
                        </td>
                        <td>
                          <select key={app.stage} className={`tracker-inline-stage stage-${app.stage}`} aria-label={`Change stage for ${app.title}`} defaultValue={app.stage}
                            onChange={(event) => void updateRow(app, { stage: event.currentTarget.value })}>
                            {stages.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
                          </select>
                        </td>
                        <td className="tracker-place">
                          <span className="tracker-cell-text">{app.location_text || "Unspecified"}</span>
                          <small>{sourceLabel(app.source)}</small>
                        </td>
                        <td className="tracker-applied">
                          <input key={app.applied_at || ""} className="tracker-inline-date" type="date" defaultValue={toDateInput(app.applied_at)}
                            aria-label={`Applied date for ${app.title}`}
                            onChange={(event) => {
                              const input = event.currentTarget;
                              if (input.validity.badInput) return;
                              void updateRow(app, { applied_at: dateIso(input.value) });
                            }} />
                        </td>
                        <td className="tracker-updated">
                          <span title={new Date(app.updated_at).toLocaleString()}>{formatRelativeTime(app.updated_at)}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <div id="tracker-empty" className="empty-state" hidden={Boolean(items.length) || loading}>
                  <svg className="tracker-empty-icon" fill="none" stroke="currentColor" strokeWidth="1.7" width="28" height="28" aria-hidden="true">
                    <use href="/icons.svg#briefcase" />
                  </svg>
                  <h3>No applications found</h3>
                  <p>Try a broader search or add an application.</p>
                </div>
                <GlassCard id="tracker-bulk-bar" className="tracker-bulk-bar" padding="6px 8px 6px 16px" radius="999px" hidden={!selected.size}>
                  <strong><span id="tracker-selected-count">{selected.size.toLocaleString()}</span> selected</strong>
                  <ApplicationChoice id="tracker-bulk-stage" label="Selected application stages" compact value=""
                    choices={[{ value: "", label: "Move to…" }, ...stages]} hideChoice={(option) => option.value === ""}
                    onChange={(value) => void moveSelected(value)} />
                  <GlassButton id="tracker-bulk-delete" size="sm" variant="tinted" destructive onClick={() => void deleteSelected()}>Delete</GlassButton>
                  <GlassButton id="tracker-clear-selection" size="sm" onClick={() => setSelected(new Set())}>Clear</GlassButton>
                </GlassCard>
              </div>
              <div className="tracker-pagination">
                <span id="tracker-page-summary" role="status">{summary}</span>
                <div>
                  <GlassButton id="tracker-page-prev" size="sm" disabled={page <= 1} onClick={() => setPage((current) => current - 1)}>Previous</GlassButton>
                  <GlassButton id="tracker-page-next" size="sm" disabled={page >= totalPages} onClick={() => setPage((current) => current + 1)}>Next</GlassButton>
                </div>
                <div className="record-page-size">
                  Rows <ApplicationChoice id="tracker-page-size" label="Rows per page" compact value={String(pageSize)} choices={PAGE_SIZES}
                    onChange={(value) => { setPageSize(Number(value)); setPage(1); }} />
                </div>
              </div>
            </div>
          </div>
          <aside id="tracker-detail-drawer" className={`tracker-detail-drawer applications-detail-pane${openApp ? " open" : ""}`}
            aria-hidden={!openApp} aria-labelledby="drawer-title" data-stage={openStage} data-origin-type={openApp?.origin_type}
            onKeyDown={(event) => { if (event.key === "Escape") close(); }}>
            {openApp && (
              <ApplicationRecord ref={record} app={openApp} onClose={close} onSaved={load}
                onDeleted={async () => { close(); await load(); }} />
            )}
          </aside>
        </div>
      </section>
      <ApplicationForm onCreated={async (app) => { await load(); opening.current++; setOpenApp(app); }} />
    </div>
  );
}
