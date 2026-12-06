import { configureTelemetry } from "../../shared/lib/telemetry";
import { beaconTelemetryEvents, sendTelemetryEvents } from "./api";

export { PreferencesPanel } from "./PreferencesPanel";
export {
  deleteFeedbackOverride,
  getCareerPreferences,
  getFeedbackInsights,
  updateCareerPreferences,
  upsertFeedbackOverride,
  type CareerPreferenceItem,
  type FeedbackInsights,
  type FeedbackOverride,
} from "./api";

export function initFeedbackTelemetry(): void {
  configureTelemetry(sendTelemetryEvents, beaconTelemetryEvents);
}
