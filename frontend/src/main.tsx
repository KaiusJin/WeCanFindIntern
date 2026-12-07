import "./app/styles";
import { setGlassQuality } from "@zakisheriff/liquid-glass";
import { createRoot } from "react-dom/client";
import { App } from "./app/App";
import { initFeedbackTelemetry } from "./features/feedback";
import { loadSettings } from "./features/settings";
import { desktopBridge } from "./shared/lib/desktop";
import { confirmDecision, showToast } from "./shared/ui/feedback";

// Keep resting glass at blur + rim only; inner scroll containers do not trigger window-scroll
// refraction throttling, so full SVG feDisplacementMap refraction drops frames on Electron.
setGlassQuality("low");

const desktop = desktopBridge();
desktop?.onOperationError?.((title, message) => showToast(message, { title, variant: "error" }));
desktop?.onRestoreConfirmation?.(() => confirmDecision({
  title: "Replace the local database?",
  message: "The app will back up your current data, restore the selected backup, and restart. If the restore fails, the app will recover your current data from the safety backup.",
  confirmLabel: "Restore and restart",
  destructive: true,
}));

createRoot(document.getElementById("root")!).render(<App />);
// AI features read the saved settings; load them right after the shell renders.
initFeedbackTelemetry();
void loadSettings();
