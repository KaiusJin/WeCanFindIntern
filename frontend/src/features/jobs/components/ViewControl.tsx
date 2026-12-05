import { GlassSegmented } from "@zakisheriff/liquid-glass";
import { navigate } from "../../../shared/lib/navigation";
import { Icon } from "../../../shared/ui/Icon";

const views = [
  { label: "List", icon: <Icon name="list" /> },
  { label: "Map", icon: <Icon name="map" /> },
];

/** Switch public jobs between the list and the Opportunity Map. */
export function ViewControl({ view }: { view: "list" | "map" }) {
  return (
    <div data-public-jobs-view={view}>
      <div id="public-view-control">
        <GlassSegmented className="posting-view-segments" aria-label="Public jobs view" size="sm" options={views}
          value={view === "map" ? 1 : 0} onChange={(index) => navigate(index === 1 ? "tab-heatmap" : "tab-jobs")} />
      </div>
    </div>
  );
}
