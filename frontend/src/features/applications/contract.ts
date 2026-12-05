// Stage and source names come from the server; these are the fallbacks.
import { getJson } from "../../shared/lib/http";
import { createStore, useStore } from "../../shared/lib/store";

type Contract = { stages: Record<string, string>; sources: Record<string, string> };

export const contract = createStore<Contract>({
  stages: { interested: "Interested", applied: "Applied", interview: "Interview", offer: "Offer", rejected: "Rejected" },
  sources: {
    wecanfindintern: "WeCanFindIntern", linkedin: "LinkedIn", indeed: "Indeed", glassdoor: "Glassdoor",
    zip_recruiter: "ZipRecruiter", google: "Google Jobs", waterloo_work: "WaterlooWorks", other: "Other",
  },
});

let loading: Promise<void> | null = null;

export function loadContract(): Promise<void> {
  loading ??= getJson<Partial<Contract>>("/api/v1/tracker/contract", { failure: "Could not load Tracker contract" })
    .then((loaded) => {
      const current = contract.get();
      contract.set({
        stages: loaded.stages && Object.keys(loaded.stages).length ? loaded.stages : current.stages,
        sources: loaded.sources && Object.keys(loaded.sources).length ? loaded.sources : current.sources,
      });
    })
    .catch((error) => {
      loading = null;
      console.warn("Using fallback Tracker contract:", error);
    });
  return loading;
}

export function stageLabel(stage: string): string {
  return contract.get().stages[stage] || String(stage || "").replaceAll("_", " ").replace(/\b\w/g, (char) => char.toUpperCase());
}

export function useContract() {
  const value = useStore(contract);
  return {
    stages: Object.entries(value.stages).map(([key, label]) => ({ value: key, label })),
    sources: Object.entries(value.sources).map(([key, label]) => ({ value: key, label })),
    sourceLabel: (source?: string) => value.sources[source || ""] || "Other",
  };
}
