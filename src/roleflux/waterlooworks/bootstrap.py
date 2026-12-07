"""Composition root for the local WaterlooWorks bounded context."""

from __future__ import annotations

import os

from roleflux.waterlooworks.application.runtime import WaterlooWorksRuntime
from roleflux.waterlooworks.domain.boards import WATERLOOWORKS_BOARDS
from roleflux.waterlooworks.infrastructure.browser.application_reader import (
    ChromeApplicationReader,
)
from roleflux.waterlooworks.infrastructure.browser.job_reader import ChromeJobReader
from roleflux.waterlooworks.infrastructure.browser.session import (
    ChromeSession,
    find_chrome_binary,
)
from roleflux.waterlooworks.infrastructure.persistence.repository import (
    WaterlooWorksRepository,
)
from roleflux.waterlooworks.infrastructure.settings import (
    waterlooworks_database_path,
    waterlooworks_profile_path,
)
from roleflux.waterlooworks.service import WaterlooWorksService


def create_waterlooworks_service() -> WaterlooWorksService:
    session = ChromeSession(
        profile_dir=waterlooworks_profile_path(),
        start_url=os.getenv("WATERLOOWORKS_URL", WATERLOOWORKS_BOARDS[0][1]),
        chrome_binary=os.getenv("WATERLOOWORKS_CHROME_BINARY") or find_chrome_binary(),
    )
    runtime = WaterlooWorksRuntime(
        session=session,
        repository=WaterlooWorksRepository(waterlooworks_database_path()),
    )
    return WaterlooWorksService(
        runtime,
        job_reader=ChromeJobReader(session),
        application_reader=ChromeApplicationReader(session),
    )
