// Every workspace tab and the feature page that fills it. Pages mount the first time
// their tab opens and stay mounted, so switching tabs keeps their state.
import type { ComponentType } from "react";
import type { TabId } from "../shared/lib/navigation";
import { ApplicationsPage } from "../features/applications";
import { AssistantPage } from "../features/assistant";
import { CoverLetterPage } from "../features/cover-letter";
import { GrowthPage } from "../features/growth";
import { InterviewPage } from "../features/interview";
import { OpportunityMapPage, PublicJobsPage } from "../features/jobs";
import { KnowledgePage } from "../features/knowledge";
import { WaterlooWorksPage } from "../features/waterlooworks";
import { ProfilePage } from "../features/profile";
import { JobMatchPage, ResumeScorePage } from "../features/resume";
import { SettingsPage } from "../features/settings";

export type TabPage = { tab: TabId; className?: string; Page: ComponentType };

export const tabPages: TabPage[] = [
  { tab: "tab-agent", Page: AssistantPage },
  { tab: "tab-jobs", className: "posting-page", Page: PublicJobsPage },
  { tab: "tab-heatmap", Page: OpportunityMapPage },
  { tab: "tab-waterlooworks", className: "posting-page", Page: WaterlooWorksPage },
  { tab: "tab-ats-score", className: "diagnostic-page", Page: ResumeScorePage },
  { tab: "tab-ats-match", className: "diagnostic-page", Page: JobMatchPage },
  { tab: "tab-cover-letter", Page: CoverLetterPage },
  { tab: "tab-interview", className: "practice-room", Page: InterviewPage },
  { tab: "tab-tracker", Page: ApplicationsPage },
  { tab: "tab-knowledge", Page: KnowledgePage },
  { tab: "tab-growth", Page: GrowthPage },
  { tab: "tab-profile", Page: ProfilePage },
  { tab: "tab-settings", Page: SettingsPage },
];
