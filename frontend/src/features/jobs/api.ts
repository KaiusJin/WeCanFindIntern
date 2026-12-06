import { getJson } from "../../shared/lib/http";
import type { PublicJob } from "../../shared/posting";
import type { Facets } from "./model";
import type { FeatureCollection, Geometry } from "geojson";
import type { Topology, GeometryCollection } from "topojson-specification";

export const loadMapGeometry = () => Promise.all([
  getJson<Topology<{ states: GeometryCollection }>>("/geo/us-states-10m.json"),
  getJson<FeatureCollection<Geometry, { name: string; code?: string }>>("/geo/canada-provinces.geojson"),
]);

export type JobPage = { items: PublicJob[]; next_cursor?: string | null; has_more?: boolean; total_count?: number; last_updated_at?: string };

export function searchJobs(params: URLSearchParams, signal: AbortSignal): Promise<JobPage> {
  return getJson(`/api/v1/jobs?${params}`, { signal, failure: "Search failed" });
}

export function loadFacets(location?: { country?: string[]; region?: string[] }): Promise<Facets> {
  const params = new URLSearchParams();
  location?.country?.forEach((value) => params.append("country", value));
  location?.region?.forEach((value) => params.append("region", value));
  const query = params.toString();
  return getJson<Facets>(query ? `/api/v1/jobs/facets?${query}` : "/api/v1/jobs/facets");
}

export const loadJob = (id: string, signal: AbortSignal) =>
  getJson<PublicJob>(`/api/v1/jobs/${encodeURIComponent(id)}`, { signal, failure: "Could not load job details" });

export type GeoDistribution = {
  total: number;
  by_country?: Record<string, number>;
  regions: { country: string; region_code: string; count: number }[];
};

export const loadGeoDistribution = () => getJson<GeoDistribution>("/api/v1/jobs/geo-distribution", { failure: "Could not load distribution data." });
