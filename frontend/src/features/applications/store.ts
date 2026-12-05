import { on } from "../../shared/events";
import { navigate } from "../../shared/lib/navigation";
import { createStore } from "../../shared/lib/store";

/** The application another feature asked to show; `id` makes repeated requests distinct. */
export const openRequest = createStore<{ applicationId: string; id: number } | null>(null);
let nextId = 0;

on("applications:open", ({ applicationId }) => {
  navigate("tab-tracker");
  if (applicationId) openRequest.set({ applicationId, id: ++nextId });
});
