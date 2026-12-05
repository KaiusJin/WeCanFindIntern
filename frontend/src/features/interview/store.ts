import { on, type JobContext } from "../../shared/events";
import { navigate } from "../../shared/lib/navigation";
import { createStore } from "../../shared/lib/store";

export const incomingJob = createStore<{ job: JobContext; id: number } | null>(null);
let nextId = 0;

on("job:send-to", ({ target, job }) => {
  if (target !== "interview") return;
  incomingJob.set({ job, id: ++nextId });
  navigate("tab-interview");
});
