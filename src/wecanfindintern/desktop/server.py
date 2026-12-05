"""Packaged FastAPI sidecar entry point launched by Electron."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import socket
import sys
from pathlib import Path

import uvicorn

from wecanfindintern.desktop.runtime import DesktopPaths
from wecanfindintern.desktop.schema import initialize_database


def _configure_logging(log_dir: Path) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[
            logging.FileHandler(log_dir / "backend.log", encoding="utf-8"),
            logging.StreamHandler(sys.stderr),
        ],
    )


async def _serve(
    host: str,
    port: int,
    *,
    manifest_url: str,
    sync_lock_path: Path,
    desktop_token: str,
) -> None:
    from wecanfindintern.api.app import create_app

    listen_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listen_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listen_socket.bind((host, port))
    listen_socket.listen(2048)
    actual_port = int(listen_socket.getsockname()[1])

    config = uvicorn.Config(
        create_app(
            manifest_url=manifest_url,
            sync_lock_path=sync_lock_path,
            desktop_token=desktop_token,
        ),
        host=host,
        port=actual_port,
        log_config=None,
        access_log=False,
        server_header=False,
        proxy_headers=False,
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve(sockets=[listen_socket]))
    while not server.started and not task.done():
        await asyncio.sleep(0.02)
    if task.done():
        await task
        raise RuntimeError("Desktop API stopped before becoming ready")
    print(
        json.dumps({"type": "ready", "host": host, "port": actual_port}),
        flush=True,
    )
    await task


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    if args.host not in {"127.0.0.1", "::1"}:
        parser.error("The desktop sidecar may only bind to loopback")

    paths = DesktopPaths.from_env()
    paths.apply_environment()
    _configure_logging(paths.logs)

    desktop_token = os.getenv("WCFI_DESKTOP_TOKEN", "")
    if len(desktop_token) < 32:
        parser.error("WCFI_DESKTOP_TOKEN must contain at least 32 characters")
    if not paths.web.is_dir():
        parser.error(f"Packaged web resources are missing: {paths.web}")

    if initialize_database(
        user_db_path=paths.user_database,
        catalog_db_path=paths.catalog_database,
    ):
        logging.getLogger(__name__).info("Initialized desktop SQLite databases")
    asyncio.run(
        _serve(
            args.host,
            args.port,
            manifest_url=paths.public_job_manifest,
            sync_lock_path=paths.runtime / "job-sync.lock",
            desktop_token=desktop_token,
        )
    )


if __name__ == "__main__":
    main()
