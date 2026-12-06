# desktop (backend side)

Entry point for the packaged backend that Electron starts.

- `server.py` — starts the app on a loopback port with the desktop token,
  writes `backend.log` to the logs folder.
- `runtime.py` — resolves bundled resources and writable per-user paths.
- `schema.py` — creates both databases on first run.

See `desktop/README.md` at the repository root for the Electron app.
