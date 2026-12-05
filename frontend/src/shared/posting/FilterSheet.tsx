// The filter popover beside a board's search: grouped facets, Reset and Show results.
import { GlassButton, GlassCard, GlassSegmented } from "@zakisheriff/liquid-glass";
import { useEffect, useRef, type ReactNode } from "react";
import { Icon } from "../ui/Icon";

type Props = {
  id: string;
  /** The tab whose popovers close when another tab opens. */
  tab: string;
  label: string;
  triggerId: string;
  groups: { label: string; icon: string; content: ReactNode }[];
  group: number;
  onGroupChange: (group: number) => void;
  /** An open picker inside closes when the sheet closes or a group tab gets focus. */
  onClosePickers: () => void;
  onReset: () => void;
  onShowResults: () => void;
  resultsLabel: string;
  closeId: string;
  resetId: string;
  showId: string;
  resultsLabelId: string;
};

export function FilterSheet(props: Props) {
  const { id, groups, group } = props;
  const sheet = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLDivElement>(null);
  const latest = useRef(props);
  latest.current = props;

  // Place the sheet under its trigger, and keep the trigger's expanded state in step.
  useEffect(() => {
    const element = sheet.current;
    if (!element) return;
    function onToggle(event: Event) {
      const open = (event as ToggleEvent).newState === "open";
      const trigger = document.getElementById(latest.current.triggerId);
      trigger?.setAttribute("aria-expanded", String(open));
      if (!open) {
        latest.current.onClosePickers();
        return;
      }
      if (!trigger || !element) return;
      const rect = trigger.getBoundingClientRect();
      element.style.setProperty("--filter-top", `${Math.min(rect.bottom + 8, window.innerHeight * 0.3)}px`);
      element.style.setProperty("--filter-right", `${window.innerWidth - rect.right}px`);
    }
    element.addEventListener("beforetoggle", onToggle);
    return () => element.removeEventListener("beforetoggle", onToggle);
  }, []);

  return (
    <GlassCard ref={sheet} popover="auto" role="dialog" data-workspace-popover={props.tab} id={id} className="filters-panel filter-sheet"
      padding="0" radius="26px" aria-label={props.label}>
      <div className="facet-panel"
        onClick={(event) => { if (!(event.target as HTMLElement).closest(".multi-filter")) props.onClosePickers(); }}
        onFocus={(event) => { if ((event.target as HTMLElement).closest('[role="tablist"], [role="radiogroup"]')) props.onClosePickers(); }}
        onKeyDown={(event) => {
          if (event.key !== "Escape") return;
          const open = sheet.current?.querySelector<HTMLElement>(".facet-picker.open");
          if (!open) return;
          event.preventDefault();
          event.stopPropagation();
          props.onClosePickers();
          open.querySelector<HTMLElement>(".multi-filter-trigger")?.focus();
        }}>
        <header className="facet-panel-heading">
          <h2>Filter jobs</h2>
          <GlassButton id={props.closeId} type="button" size="sm" icon={<Icon name="close" />} aria-label="Close filters"
            popoverTarget={id} popoverTargetAction="hide" />
        </header>
        <div className="facet-tabs">
          <GlassSegmented aria-label="Filter groups" size="sm" value={group}
            options={groups.map((item) => ({ label: item.label, icon: <Icon name={item.icon} /> }))}
            onChange={(index) => { props.onGroupChange(index); body.current?.scrollTo({ top: 0 }); }} />
        </div>
        <div className="facet-panel-body" ref={body}>
          {groups.map((item, index) => (
            <section key={item.label} className="facet-grid" role="tabpanel" id={`${id}-group-${index}`} aria-label={item.label} hidden={group !== index}>
              {item.content}
            </section>
          ))}
        </div>
        <footer className="facet-panel-footer">
          <GlassButton id={props.resetId} size="sm" type="button" onClick={props.onReset}>Reset filters</GlassButton>
          <GlassButton id={props.showId} size="sm" type="button" variant="filled" onClick={props.onShowResults}>
            <span id={props.resultsLabelId}>{props.resultsLabel}</span>
          </GlassButton>
        </footer>
      </div>
    </GlassCard>
  );
}
