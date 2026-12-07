# Desktop app

Electron shell for macOS and Windows. It runs the packaged backend and shows the UI.

## Startup

1. Apply a pending database restore, if one is scheduled.
2. Start the backend binary on a loopback port with a random token.
   Only this window can call the API.
3. Open the window and the tray.

## Features

- **Secrets** — AI provider keys are encrypted with the OS keychain (`safeStorage`).
- **Backups** — automatic daily backup of `user.sqlite3`, keeping the last 14.
  Manual backup and restore from the tray. A restore runs on next start.
- **Job sync** — the backend pulls the public job feed; the tray can start a sync.
- **Window style** — glass material and title bar style per platform, saved per user.

## Files

| Path | Holds |
|---|---|
| `src/main.js` | Window, tray, IPC, startup and shutdown |
| `src/backend.js` | Starts and stops the backend |
| `src/backups.js`, `src/secrets.js`, `src/window-style.js`, `src/paths.js` | Features above |
| `src/preload.js` | The `window.weCanFindInternDesktop` bridge for the UI |
| `build/` | PyInstaller spec and backend build script |
| `resources/` | Built backend binaries (not committed) |

User data lives in the OS app data folder: `data/` (databases), `backups/`, `logs/`, `runtime/`.

## Build

```sh
.venv/bin/python desktop/build/build_backend.py   # backend binary
npm --prefix frontend run build
npm --prefix desktop run make                     # installer
```

Use Node 22, as the release workflow does. Under newer Node versions
`electron-forge package` stops while unpacking Electron and still exits 0.

`.github/workflows/desktop-release.yml` builds releases.
