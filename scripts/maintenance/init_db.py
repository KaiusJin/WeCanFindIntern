#!/usr/bin/env python3
"""Initialize the local dual-SQLite desktop databases (user.sqlite3 and catalog.sqlite3)."""

from __future__ import annotations

import argparse
from pathlib import Path

from wecanfindintern.desktop.schema import initialize_database
from wecanfindintern.platform.config import Settings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema-dir", type=Path, default=None)
    args = parser.parse_args()
    settings = Settings.from_env()
    created = initialize_database(
        user_db_path=settings.user_db_path,
        catalog_db_path=settings.catalog_db_path,
        schema_dir=args.schema_dir or settings.schema_dir,
    )
    print(
        f"Databases initialized at {settings.user_db_path.parent}."
        if created
        else f"Databases already initialized at {settings.user_db_path.parent}."
    )


if __name__ == "__main__":
    main()
