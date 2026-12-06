import { createStore } from "../../shared/lib/store";

/** A region picked on the Opportunity Map, for the job list to filter by. */
export const regionRequest = createStore<{ country: string; region: string; id: number } | null>(null);
let nextId = 0;

export function requestRegion(country: string, region: string) {
  regionRequest.set({ country, region, id: ++nextId });
}

/** Bumped when a background public job sync finishes so the Opportunity Map refreshes. */
export const publicJobsFeedVersion = createStore(0);

export function notifyPublicJobsUpdated() {
  publicJobsFeedVersion.set(publicJobsFeedVersion.get() + 1);
}
