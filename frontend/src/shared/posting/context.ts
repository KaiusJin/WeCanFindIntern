import type { JobContext } from "../events";
import { createStore } from "../lib/store";

/** The last viewed posting is available to career tools even after its board is hidden. */
export const activeJobContext = createStore<JobContext | null>(null);
