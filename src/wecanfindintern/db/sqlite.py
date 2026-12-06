"""WAL-backed SQLite store with a read connection pool and Priority Single Writer Queue."""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import logging
import queue
import sqlite3
import threading
from collections.abc import Callable
from itertools import count
from pathlib import Path
from typing import Any, TypeVar

T = TypeVar("T")

WRITE_PRIORITY_USER = 0
WRITE_PRIORITY_BACKGROUND = 1
_WRITE_PRIORITY_SHUTDOWN = 99

logger = logging.getLogger(__name__)


def _dict_row_factory(cursor: sqlite3.Cursor, row: tuple[Any, ...]) -> dict[str, Any]:
    return {col[0]: row[idx] for idx, col in enumerate(cursor.description)}


def configure_sqlite_connection(
    conn: sqlite3.Connection,
    *,
    read_only: bool = False,
    busy_timeout_ms: int = 5000,
    cache_size_kb: int = 16000,
    mmap_size_bytes: int = 67108864,
    row_factory: Any = _dict_row_factory,
) -> None:
    """Apply consistent WAL, durability, cache, and timeout PRAGMAs to a SQLite connection."""
    conn.row_factory = row_factory
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)};")
    conn.execute("PRAGMA temp_store = MEMORY;")
    conn.execute(f"PRAGMA cache_size = -{abs(cache_size_kb)};")
    if mmap_size_bytes > 0:
        conn.execute(f"PRAGMA mmap_size = {mmap_size_bytes};")
    if read_only:
        conn.execute("PRAGMA query_only = ON;")
    else:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA wal_autocheckpoint = 1000;")


def _configure_connection(
    conn: sqlite3.Connection,
    *,
    read_only: bool,
    cache_size_kb: int,
    mmap_size_bytes: int,
) -> None:
    configure_sqlite_connection(
        conn,
        read_only=read_only,
        cache_size_kb=cache_size_kb,
        mmap_size_bytes=mmap_size_bytes,
    )


class SqliteStore:
    """Thread-safe, async-friendly SQLite database handle.

    - All writes are serialized through a dedicated background writer thread using a
      priority queue and explicit ``BEGIN IMMEDIATE`` transactions, eliminating
      ``SQLITE_BUSY`` contention and lock-upgrade deadlocks.
    - All reads run concurrently on a bounded pool of read-only WAL connections.
    """

    def __init__(
        self,
        path: Path,
        *,
        name: str = "sqlite",
        read_pool_size: int = 6,
        cache_size_kb: int = 16000,
        mmap_size_bytes: int = 67108864,
    ) -> None:
        self.path = Path(path).expanduser().resolve()
        self.name = name
        self._read_pool_size = max(1, read_pool_size)
        self._cache_size_kb = cache_size_kb
        self._mmap_size_bytes = mmap_size_bytes

        self._read_pool: queue.LifoQueue[sqlite3.Connection] = queue.LifoQueue(
            maxsize=self._read_pool_size
        )
        self._all_readers: list[sqlite3.Connection] = []
        self._write_queue: queue.PriorityQueue[
            tuple[
                int,
                int,
                Callable[[sqlite3.Connection], Any] | None,
                concurrent.futures.Future[Any],
            ]
        ] = queue.PriorityQueue()
        self._seq = count(1)
        self._writer_thread: threading.Thread | None = None
        self._closed = True
        self._open_lock = threading.Lock()

    def open_sync(
        self,
        *,
        schema_sql: str | None = None,
        migrate: Callable[[sqlite3.Connection], None] | None = None,
    ) -> None:
        with self._open_lock:
            if not self._closed:
                return
            self.path.parent.mkdir(parents=True, exist_ok=True)

            # Initialize WAL and apply schema before opening read-only connections.
            bootstrap = sqlite3.connect(
                self.path,
                timeout=10.0,
                isolation_level=None,
                check_same_thread=False,
            )
            try:
                _configure_connection(
                    bootstrap,
                    read_only=False,
                    cache_size_kb=self._cache_size_kb,
                    mmap_size_bytes=self._mmap_size_bytes,
                )
                if migrate is not None:
                    migrate(bootstrap)
                if schema_sql:
                    bootstrap.executescript(schema_sql)
            finally:
                bootstrap.close()

            self._all_readers.clear()
            while not self._read_pool.empty():
                try:
                    self._read_pool.get_nowait()
                except queue.Empty:
                    break
            for _ in range(self._read_pool_size):
                reader = sqlite3.connect(
                    self.path,
                    timeout=5.0,
                    isolation_level=None,
                    check_same_thread=False,
                )
                _configure_connection(
                    reader,
                    read_only=True,
                    cache_size_kb=self._cache_size_kb,
                    mmap_size_bytes=self._mmap_size_bytes,
                )
                self._all_readers.append(reader)
                self._read_pool.put(reader)

            self._closed = False
            ready = threading.Event()
            self._writer_thread = threading.Thread(
                target=self._writer_loop,
                args=(ready,),
                name=f"sqlite-writer-{self.name}",
                daemon=True,
            )
            self._writer_thread.start()
            ready.wait(timeout=10.0)

    async def open(
        self,
        *,
        schema_sql: str | None = None,
        migrate: Callable[[sqlite3.Connection], None] | None = None,
    ) -> None:
        await asyncio.to_thread(self.open_sync, schema_sql=schema_sql, migrate=migrate)

    def _writer_loop(self, ready: threading.Event) -> None:
        conn = sqlite3.connect(
            self.path,
            timeout=10.0,
            isolation_level=None,
            check_same_thread=True,
        )
        _configure_connection(
            conn,
            read_only=False,
            cache_size_kb=self._cache_size_kb,
            mmap_size_bytes=self._mmap_size_bytes,
        )
        ready.set()
        try:
            while True:
                _prio, _seq, fn, fut = self._write_queue.get()
                if fn is None:
                    fut.set_result(None)
                    break
                if fut.cancelled():
                    continue
                try:
                    conn.execute("BEGIN IMMEDIATE;")
                    result = fn(conn)
                    conn.execute("COMMIT;")
                except BaseException as exc:
                    try:
                        if conn.in_transaction:
                            conn.execute("ROLLBACK;")
                    except sqlite3.Error:
                        pass
                    if not fut.cancelled():
                        fut.set_exception(exc)
                else:
                    if not fut.cancelled():
                        fut.set_result(result)
        finally:
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except sqlite3.Error as exc:
                logger.debug("WAL checkpoint on close skipped for %s: %s", self.name, exc)
            conn.close()

    def _submit_write(
        self,
        fn: Callable[[sqlite3.Connection], T],
        *,
        priority: int = WRITE_PRIORITY_USER,
    ) -> concurrent.futures.Future[T]:
        if self._closed:
            raise RuntimeError(f"SqliteStore '{self.name}' is closed")
        fut: concurrent.futures.Future[T] = concurrent.futures.Future()
        self._write_queue.put((priority, next(self._seq), fn, fut))
        return fut

    def write_sync(
        self,
        fn: Callable[[sqlite3.Connection], T],
        *,
        priority: int = WRITE_PRIORITY_USER,
    ) -> T:
        return self._submit_write(fn, priority=priority).result()

    async def write(
        self,
        fn: Callable[[sqlite3.Connection], T],
        *,
        priority: int = WRITE_PRIORITY_USER,
    ) -> T:
        fut = self._submit_write(fn, priority=priority)
        return await asyncio.wrap_future(fut)

    def read_sync(self, fn: Callable[[sqlite3.Connection], T]) -> T:
        if self._closed:
            raise RuntimeError(f"SqliteStore '{self.name}' is closed")
        conn = self._read_pool.get()
        try:
            return fn(conn)
        finally:
            self._read_pool.put(conn)

    async def read(self, fn: Callable[[sqlite3.Connection], T]) -> T:
        return await asyncio.to_thread(self.read_sync, fn)

    def checkpoint_sync(self, mode: str = "PASSIVE") -> tuple[int, int, int]:
        if mode not in {"PASSIVE", "FULL", "RESTART", "TRUNCATE"}:
            raise ValueError(f"Invalid checkpoint mode: {mode}")

        def _op(conn: sqlite3.Connection) -> tuple[int, int, int]:
            row = conn.execute(f"PRAGMA wal_checkpoint({mode});").fetchone()
            if not row:
                return (0, 0, 0)
            values = list(row.values())
            return (int(values[0]), int(values[1]), int(values[2]))

        # Checkpoint cannot run inside an active transaction, so run on a short dedicated conn.
        conn = sqlite3.connect(self.path, timeout=5.0, isolation_level=None)
        try:
            conn.row_factory = _dict_row_factory
            conn.execute("PRAGMA busy_timeout = 5000;")
            return _op(conn)
        finally:
            conn.close()

    async def checkpoint(self, mode: str = "PASSIVE") -> tuple[int, int, int]:
        return await asyncio.to_thread(self.checkpoint_sync, mode)

    def backup_to_sync(self, destination: Path) -> Path:
        """Create a consistent, compact standalone SQLite backup using VACUUM INTO."""

        dest = Path(destination).expanduser().resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            dest.unlink()
        conn = sqlite3.connect(self.path, timeout=15.0, isolation_level=None)
        try:
            conn.execute("PRAGMA busy_timeout = 15000;")
            conn.execute("VACUUM INTO ?;", (str(dest),))
        finally:
            conn.close()
        return dest

    async def backup_to(self, destination: Path) -> Path:
        return await asyncio.to_thread(self.backup_to_sync, destination)

    def close_sync(self) -> None:
        with self._open_lock:
            if self._closed:
                return
            self._closed = True
            fut: concurrent.futures.Future[Any] = concurrent.futures.Future()
            self._write_queue.put((_WRITE_PRIORITY_SHUTDOWN, next(self._seq), None, fut))
            try:
                fut.result(timeout=15.0)
            except Exception as exc:
                logger.warning("Timed out draining writer queue for %s: %s", self.name, exc)
            if self._writer_thread is not None:
                self._writer_thread.join(timeout=15.0)
                self._writer_thread = None
            for reader in self._all_readers:
                with contextlib.suppress(sqlite3.Error):
                    reader.close()
            self._all_readers.clear()

    async def close(self) -> None:
        await asyncio.to_thread(self.close_sync)
