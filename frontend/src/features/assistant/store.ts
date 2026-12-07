import { on, type JobContext } from "../../shared/events";
import { navigate } from "../../shared/lib/navigation";
import { createStore } from "../../shared/lib/store";

export const incomingJob = createStore<JobContext | null>(null);
export const incomingSession = createStore<string | null>(null);
on("assistant:open-session", ({ sessionId }) => {
  incomingSession.set(sessionId);
  navigate("tab-agent");
});
on("job:send-to", ({ target, job }) => {
  if (target !== "assistant") return;
  incomingJob.set(job);
  navigate("tab-agent");
});
