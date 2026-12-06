// The bridge the Electron preload script exposes. Absent when the app runs in a browser.
export type DesktopBridge = {
  windowStyle?: { titleBar?: string; theme?: string };
  setWindowStyle?: (key: string, value: string) => Promise<unknown>;
  getSyncStatus?: () => Promise<{ sync?: DesktopSyncStatus }>;
  onOperationError?: (listener: (title: string, message: string) => void) => () => void;
  onRestoreConfirmation?: (listener: () => Promise<boolean>) => () => void;
  getAiSecrets?: () => Promise<Record<string, string>>;
  setAiSecrets?: (values: Record<string, string>) => Promise<unknown>;
  [key: string]: unknown;
};

export type DesktopSyncStatus = {
  enabled?: boolean;
  running?: boolean;
  last_result?: { status: string; version?: string | number; error_summary?: string } | null;
  last_error?: string | null;
  last_finished_at?: string | null;
};

export function desktopBridge(): DesktopBridge | undefined {
  return (window as unknown as { weCanFindInternDesktop?: DesktopBridge }).weCanFindInternDesktop;
}
