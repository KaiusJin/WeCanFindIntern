# platform

Shared runtime building blocks.

- `config.py` — `Settings.from_env()` resolves the two database paths.
  Order: `ROLEFLUX_USER_DB_PATH` / `ROLEFLUX_CATALOG_DB_PATH`, then `ROLEFLUX_USER_DATA_DIR/data`,
  then `ROLEFLUX_DATA_DIR`, then `./.runtime/data`.
- `scheduler.py` — `TaskScheduler` runs named async tasks on fixed or dynamic
  intervals, supports manual triggers, and reports each task's last result and error.
- `process_lock.py` — non-blocking file lock (Unix and Windows) so only one
  process runs a task such as feed sync.
- `sse.py` — turns async events or threaded stage callbacks into
  Server-Sent Events responses.
