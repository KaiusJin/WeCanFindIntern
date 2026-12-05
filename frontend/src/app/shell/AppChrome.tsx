import { GlassButton, GlassCard } from "@zakisheriff/liquid-glass";
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Icon } from "../../shared/ui/Icon";
import { navigate, useActiveTab, type TabId } from "../../shared/lib/navigation";
import { navigation, navTabFor } from "./navigation";

function NavigationItems({ current, openGroup, setOpenGroup }: {
  current: TabId;
  openGroup: string | null;
  setOpenGroup: (group: string | null) => void;
}) {
  function onGroupKey(event: KeyboardEvent<HTMLDivElement>, group: string) {
    const element = event.currentTarget;
    const toggle = element.querySelector<HTMLButtonElement>(".group-toggle");
    if (!toggle) return;
    if (event.key === "Escape") {
      setOpenGroup(null);
      toggle.focus();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      setOpenGroup(group);
      const items = Array.from(element.querySelectorAll<HTMLButtonElement>(".nav-tab"));
      const index = items.indexOf(document.activeElement as HTMLButtonElement);
      const next = index === -1 && event.key === "ArrowUp" ? items.length - 1
        : (index + (event.key === "ArrowUp" ? -1 : 1) + items.length) % items.length;
      requestAnimationFrame(() => items[next]?.focus());
    }
  }

  return navigation.map(({ group, icon, items }) => {
    const groupId = "nav-" + items[0][0];
    const grouped = items.length > 1;
    const expanded = openGroup === group;
    return (
      <div className={grouped ? "nav-group" : "nav-group direct-group"} key={group}
        onKeyDown={grouped ? (event) => onGroupKey(event, group) : undefined}
        onBlur={grouped ? (event) => {
          if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget as Node) && expanded) setOpenGroup(null);
        } : undefined}>
        {grouped && (
          <GlassButton size="sm" variant="clear" className="group-toggle" type="button" aria-expanded={expanded}
            aria-controls={groupId} onClick={() => setOpenGroup(expanded ? null : group)}>
            <Icon name={icon} />
            <span>{group}</span>
            <Icon name="chevron-down" />
          </GlassButton>
        )}
        <div className="nav-items" id={groupId}>
          {items.map(([id, label, symbol]) => {
            const active = current === id;
            return (
              <GlassButton size="sm" variant="clear" key={id} className={active ? "nav-tab active" : "nav-tab"}
                data-tab={id} type="button" title={id === "tab-jobs" ? "Public Jobs · LinkedIn / Indeed" : label}
                aria-current={active ? "page" : undefined}
                onClick={(event) => {
                  const fromKeyboardFocus = event.currentTarget === document.activeElement;
                  navigate(id);
                  setOpenGroup(null);
                  if (grouped && fromKeyboardFocus) {
                    event.currentTarget.closest(".nav-group")?.querySelector<HTMLButtonElement>(".group-toggle")?.focus();
                  }
                }}>
                <Icon name={symbol} />
                <span>{label}</span>
              </GlassButton>
            );
          })}
        </div>
      </div>
    );
  });
}

function WorkspacePicker({ current }: { current: TabId }) {
  return (
    <label className="workspace-picker">
      <Icon name="grid" />
      <select id="workspace-picker" aria-label="Switch workspace" value={current}
        onChange={(event) => navigate(event.target.value as TabId)}>
        {navigation.map(({ group, items }) => {
          const options = items.map(([id, label]) => <option key={id} value={id}>{label}</option>);
          return items.length === 1 ? options : <optgroup key={group} label={group}>{options}</optgroup>;
        })}
      </select>
      <Icon name="chevron-down" />
    </label>
  );
}

function WindowToolbar() {
  const current = navTabFor(useActiveTab());
  const [openGroup, setOpenGroup] = useState<string | null>(null);
  const host = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!openGroup) return;
    const dismiss = (event: PointerEvent) => {
      if (!host.current?.contains(event.target as Node)) setOpenGroup(null);
    };
    document.addEventListener("pointerdown", dismiss);
    return () => document.removeEventListener("pointerdown", dismiss);
  }, [openGroup]);
  return (
    <header className="window-toolbar">
      <div className="window-brand">
        <a className="window-home" href="#public-jobs" aria-label="WeCanFindIntern home">
          <img src="/mark.svg" width="27" height="27" alt="" />
          <span>WeCanFindIntern</span>
        </a>
      </div>
      <nav className="toolbar-navigator" aria-label="Main navigation">
        <GlassCard className="nav-glass-plate" aria-hidden="true" radius="22px" padding="0" />
        <div id="toolbar-nav-host" ref={host}>
          <div className="app-nav">
            <NavigationItems current={current} openGroup={openGroup} setOpenGroup={setOpenGroup} />
          </div>
        </div>
        <WorkspacePicker current={current} />
      </nav>
    </header>
  );
}

export function AppChrome({ children }: { children: ReactNode }) {
  return (
    <div className="app-shell">
      <WindowToolbar />
      <div className="app-stage">
        <main id="app-main">{children}</main>
      </div>
    </div>
  );
}
