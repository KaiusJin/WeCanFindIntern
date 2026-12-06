import { useEffect, useRef, useState } from "react";
import { navigate, useActiveTab, useTabEnter } from "../../../shared/lib/navigation";
import { useStore } from "../../../shared/lib/store";
import { showToast } from "../../../shared/ui/feedback";
import { loadGeoDistribution, type GeoDistribution } from "../api";
import { ViewControl } from "../components/ViewControl";
import { publicJobsFeedVersion, requestRegion } from "../store";
import { renderMaps, type Region } from "./render";

function showRegion(country: string, region: string) {
  requestRegion(country, region);
  navigate("tab-jobs");
}

export function OpportunityMapPage() {
  const [data, setData] = useState<GeoDistribution | null>(null);
  const [names, setNames] = useState<Record<string, string>>({});
  const us = useRef<HTMLDivElement>(null);
  const ca = useRef<HTMLDivElement>(null);
  const tooltip = useRef<HTMLDivElement>(null);
  const loadedVersion = useRef(-1);
  const feedVersion = useStore(publicJobsFeedVersion);
  const active = useActiveTab() === "tab-heatmap";

  async function load(version = feedVersion) {
    if (loadedVersion.current === version) return;
    loadedVersion.current = version;
    try {
      const distribution = await loadGeoDistribution();
      setData(distribution);
      const counts: Record<string, number> = {};
      for (const region of distribution.regions) counts[`${region.country}:${region.region_code}`] = region.count;
      const maxCount = distribution.regions.length ? distribution.regions[0].count : 0;
      setNames(await renderMaps({
        us: us.current!, ca: ca.current!, counts, maxCount,
        handlers: {
          onHover(event: MouseEvent, region: Region) {
            const tip = tooltip.current;
            if (!tip?.parentElement) return;
            tip.hidden = false;
            tip.textContent = `${region.name} — ${region.count} jobs`;
            const bounds = tip.parentElement.getBoundingClientRect();
            tip.style.left = `${event.clientX - bounds.left + 14}px`;
            tip.style.top = `${event.clientY - bounds.top + 14}px`;
          },
          onLeave() {
            if (tooltip.current) tooltip.current.hidden = true;
          },
          onSelect: (region: Region) => showRegion(region.country, region.code!),
        },
      }));
    } catch (error) {
      console.error("Opportunity map failed:", error);
      loadedVersion.current = -1;
      showToast("Could not load the opportunity map. Try reopening the map.", { variant: "error" });
    }
  }

  useTabEnter("tab-heatmap", () => void load(publicJobsFeedVersion.get()));
  useEffect(() => {
    if (active && loadedVersion.current !== feedVersion) void load(feedVersion);
  }, [active, feedVersion]);

  const maxCount = data?.regions[0]?.count ?? 0;
  const top = data?.regions.slice(0, 12) ?? [];
  return (
    <section className="atlas-workspace">
      <header className="atlas-heading posting-view-heading">
        <h1>Opportunity Map</h1>
        <ViewControl view="map" />
      </header>
      <aside className="atlas-index" aria-label="Regional job distribution">
        <section>
          <h2>Openings by region</h2>
          <div id="heatmap-top-list" className="heatmap-top-list">
            {data && !top.length && "No regional openings yet."}
            {top.map((region) => {
              const width = data?.total ? Math.round((region.count / data.total) * 100) : 0;
              return (
                <button key={`${region.country}:${region.region_code}`} className="heatmap-top-row control-glass" type="button"
                  onClick={() => showRegion(region.country, region.region_code)}>
                  <span className="heatmap-top-country">{region.country === "CA" ? "CA" : "US"}</span>
                  <span className="heatmap-top-name">{names[`${region.country}:${region.region_code}`] || region.region_code}</span>
                  <span className="heatmap-top-bar"><span style={{ width: `${width}%` }} /></span>
                  <span className="heatmap-top-count">{region.count}</span>
                </button>
              );
            })}
          </div>
        </section>
        <section className="atlas-key">
          <h2>Color scale</h2>
          <div className="heatmap-legend-bar" />
          <div className="heatmap-legend-labels">
            <span id="heatmap-legend-min">0</span>
            <span>Square-root scale</span>
            <span id="heatmap-legend-max">{data ? `${maxCount}+` : ""}</span>
          </div>
          <p className="heatmap-legend-note" id="heatmap-legend-note">{data ? "Select a state or province to see its job openings." : ""}</p>
        </section>
      </aside>
      <div className="atlas-maps">
        {([["us", "United States", us], ["ca", "Canada", ca]] as const).map(([code, country, ref]) => (
          <section className="heatmap-block" key={code}>
            <div className="heatmap-block-head">
              <h2>{country}</h2>
              <span className="heatmap-block-total" id={`heatmap-${code}-total`}>{data ? `${data.by_country?.[code.toUpperCase()] ?? 0} jobs` : ""}</span>
            </div>
            <div ref={ref} id={`heatmap-${code}`} className="heatmap-map" />
          </section>
        ))}
        <div ref={tooltip} id="heatmap-tooltip" className="heatmap-tooltip" hidden />
      </div>
    </section>
  );
}
