// Draw the US and Canada choropleths with d3.
import { geoAlbersUsa, geoMercator, geoPath, type GeoProjection } from "d3-geo";
import type { Feature as GeoFeature, FeatureCollection, Geometry } from "geojson";
import { select } from "d3-selection";
import { feature } from "topojson-client";

export const US_NAME_TO_CODE: Record<string, string> = {
  Alabama: "AL", Alaska: "AK", Arizona: "AZ", Arkansas: "AR", California: "CA", Colorado: "CO", Connecticut: "CT",
  Delaware: "DE", "District of Columbia": "DC", Florida: "FL", Georgia: "GA", Hawaii: "HI", Idaho: "ID", Illinois: "IL",
  Indiana: "IN", Iowa: "IA", Kansas: "KS", Kentucky: "KY", Louisiana: "LA", Maine: "ME", Maryland: "MD", Massachusetts: "MA",
  Michigan: "MI", Minnesota: "MN", Mississippi: "MS", Missouri: "MO", Montana: "MT", Nebraska: "NE", Nevada: "NV",
  "New Hampshire": "NH", "New Jersey": "NJ", "New Mexico": "NM", "New York": "NY", "North Carolina": "NC", "North Dakota": "ND",
  Ohio: "OH", Oklahoma: "OK", Oregon: "OR", Pennsylvania: "PA", "Rhode Island": "RI", "South Carolina": "SC",
  "South Dakota": "SD", Tennessee: "TN", Texas: "TX", Utah: "UT", Vermont: "VT", Virginia: "VA", Washington: "WA",
  "West Virginia": "WV", Wisconsin: "WI", Wyoming: "WY",
};

/** The map's blue scale, on a square-root curve so small regions stay visible. */
export function heatColor(count: number, maxCount: number): string {
  if (!count) return "var(--map-empty)";
  const weight = Math.round(100 * Math.sqrt(count / (maxCount || 1)));
  return `color-mix(in srgb, var(--map-low), var(--map-high) ${weight}%)`;
}

export type Region = { country: "US" | "CA"; code: string | null; name: string; count: number };
type Feature = GeoFeature<Geometry, { name: string; code?: string }>;
type Regions = FeatureCollection<Geometry, Feature["properties"]>;
type Handlers = { onHover: (event: MouseEvent, region: Region) => void; onLeave: () => void; onSelect: (region: Region) => void };

function draw(container: HTMLElement, features: Feature[], projection: GeoProjection, size: [number, number],
  label: string, regionOf: (feature: Feature) => Region, maxCount: number, handlers: Handlers) {
  const path = geoPath(projection);
  const d = (item: Feature) => path(item) ?? "";
  container.replaceChildren();
  const svg = select(container).append("svg").attr("viewBox", `0 0 ${size[0]} ${size[1]}`).attr("role", "group").attr("aria-label", label);
  svg.selectAll<SVGPathElement, Feature>("path").data(features).join("path")
    .attr("d", d)
    .attr("fill", (item: Feature) => heatColor(regionOf(item).count, maxCount))
    .attr("stroke", "var(--surface)")
    .attr("stroke-width", 0.7)
    .attr("class", (item: Feature) => regionOf(item).code ? "heatmap-region" : "heatmap-region heatmap-region-disabled")
    .attr("tabindex", (item: Feature) => regionOf(item).code ? 0 : null)
    .attr("role", (item: Feature) => regionOf(item).code ? "button" : null)
    .attr("aria-label", (item: Feature) => `${regionOf(item).name}, ${regionOf(item).count} jobs`)
    .on("keydown", function (this: SVGPathElement, event: KeyboardEvent) {
      if (!["Enter", " "].includes(event.key)) return;
      event.preventDefault();
      this.dispatchEvent(new Event("click"));
    })
    .on("mousemove", function (this: SVGPathElement, event: MouseEvent, item: Feature) {
      handlers.onHover(event, regionOf(item));
      select(this).attr("stroke-width", 1.6);
    })
    .on("mouseleave", function (this: SVGPathElement) {
      handlers.onLeave();
      select(this).attr("stroke-width", 0.7);
    })
    .on("click", (_event: Event, item: Feature) => {
      const region = regionOf(item);
      if (region.code) handlers.onSelect(region);
    });
}

/** Draw both maps; returns region names by `COUNTRY:CODE` for the ranked list. */
export async function renderMaps({ us, ca, counts, maxCount, handlers }: {
  us: HTMLElement; ca: HTMLElement; counts: Record<string, number>; maxCount: number; handlers: Handlers;
}): Promise<Record<string, string>> {
  const [usTopo, caGeo] = await Promise.all([
    fetch("/geo/us-states-10m.json").then((response) => response.json()),
    fetch("/geo/canada-provinces.geojson").then((response) => response.json()),
  ]);
  const usStates = feature(usTopo, usTopo.objects.states) as unknown as Regions;
  const caRegions = caGeo as Regions;
  const usRegion = (item: Feature): Region => {
    const code = US_NAME_TO_CODE[item.properties.name] || null;
    return { country: "US", code, name: item.properties.name, count: code ? counts[`US:${code}`] || 0 : 0 };
  };
  const caRegion = (item: Feature): Region => ({
    country: "CA", code: item.properties.code || null, name: item.properties.name, count: counts[`CA:${item.properties.code}`] || 0,
  });
  draw(us, usStates.features, geoAlbersUsa().fitSize([960, 600], usStates), [960, 600], "United States job distribution map", usRegion, maxCount, handlers);
  draw(ca, caRegions.features, geoMercator().fitSize([760, 560], caRegions), [760, 560], "Canada job distribution map", caRegion, maxCount, handlers);

  const names: Record<string, string> = {};
  for (const item of usStates.features) {
    const code = US_NAME_TO_CODE[item.properties.name];
    if (code) names[`US:${code}`] = item.properties.name;
  }
  for (const item of caRegions.features) names[`CA:${item.properties.code}`] = item.properties.name;
  return names;
}
