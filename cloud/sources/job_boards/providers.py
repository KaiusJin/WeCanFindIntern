"""Greenhouse, Lever and Ashby board clients that emit ``NormalizedJob`` records."""

from __future__ import annotations

import html
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Protocol

from cloud.location import (
    Location,
    country_from_field,
    parse_places,
    primary_location,
    remote_location,
    resolve_location,
)
from cloud.sources.job_boards.boards import Board
from cloud.sources.job_boards.relevance import title_kind
from cloud.sources.work_mode import source_work_mode
from wecanfindintern.domain.normalized_job import (
    NormalizedJob,
    WorkMode,
    build_source_fingerprint,
)


class HttpGet(Protocol):
    def __call__(self, url: str, params: dict[str, Any] | None = None, json: Any = None) -> Any:
        """GET (or POST ``json``); decoded JSON, or None when the board does not exist."""


@dataclass
class Scope:
    deadline: float | None = None  # clock() value; long boards stop early
    clock: Callable[[], float] = time.monotonic

    def expired(self) -> bool:
        return self.deadline is not None and self.clock() > self.deadline


@dataclass
class BoardResult:
    jobs: list[NormalizedJob]
    listed: int  # postings on the board before filtering
    exists: bool = True
    truncated: bool = False  # stopped at the deadline; the rest is polled next run


def html_to_markdown(value: str | None) -> str | None:
    if not value:
        return None
    try:
        from markdownify import markdownify
    except ImportError:  # pragma: no cover - markdownify ships with the collector deps
        text = re.sub(r"<[^>]+>", " ", value)
        return re.sub(r"[ \t]+", " ", html.unescape(text)).strip() or None
    return markdownify(value).strip() or None


def _date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, UTC).date()
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _job(
    board: Board,
    *,
    job_id: str,
    url: str,
    title: str,
    company: str | None,
    places: list[Location],
    posted: Any,
    description: str | None,
    mode: WorkMode | None,
) -> NormalizedJob | None:
    location = scoped_location(places, remote=mode is WorkMode.REMOTE)
    if location is None:
        return None
    source = board.provider
    return NormalizedJob(
        source_fingerprint=build_source_fingerprint(source, job_id, url),
        source=source,
        source_job_id=job_id,
        source_url=url,
        direct_url=url,
        title=title.strip(),
        company_name=company or board.company or board.token,
        ats_board=board.token,
        location=location,
        date_posted=_date(posted),
        work_mode=mode,
        description=description,
    )


def scoped_location(places: list[Location], *, remote: bool) -> Location | None:
    """The job's stored place: its first US/Canadian or Remote place; Remote when
    the board says the job is remote and none of its places is in scope."""
    location = primary_location(places)
    if location is None and remote:
        return remote_location()
    return location


def with_country(places: list[Location], country: str | None) -> list[Location]:
    """Add the board's structured country when no parsed place already carries it."""
    code = country_from_field(country)
    if code is None or any(place.country_code == code for place in places):
        return places
    return [*places, resolve_location(country=code)]


# --------------------------------------------------------------------------- Greenhouse

GREENHOUSE_API = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs"


def fetch_greenhouse(board: Board, get: HttpGet, scope: Scope) -> BoardResult:
    """List without content (small), then fetch content only for in-scope titles."""
    payload = get(GREENHOUSE_API.format(token=board.token))
    if payload is None:
        return BoardResult([], 0, exists=False)
    listed = payload.get("jobs") or []
    jobs = []
    for item in listed:
        kind = title_kind(item.get("title") or "")
        if kind is None:
            continue
        offices = [o.get("location") or o.get("name") for o in item.get("offices") or []]
        location = (item.get("location") or {}).get("name")
        places = parse_places([location, *offices])
        # Greenhouse has no work-mode field; a "Remote" location parses as Remote.
        if scoped_location(places, remote=False) is None:
            continue
        detail = get(f"{GREENHOUSE_API.format(token=board.token)}/{item['id']}") or {}
        job = _job(
            board,
            job_id=str(item["id"]),
            url=item.get("absolute_url") or "",
            title=item.get("title") or "",
            company=item.get("company_name") or detail.get("company_name"),
            places=places,
            posted=item.get("first_published") or item.get("updated_at"),
            description=html_to_markdown(html.unescape(detail.get("content") or "")),
            mode=None,
        )
        if job is not None and job.source_url:
            jobs.append(job)
    return BoardResult(jobs, len(listed))


# --------------------------------------------------------------------------- Lever

LEVER_API = "https://api.lever.co/v0/postings/{token}"


def fetch_lever(board: Board, get: HttpGet, scope: Scope) -> BoardResult:
    payload = get(LEVER_API.format(token=board.token), {"mode": "json"})
    if payload is None or not isinstance(payload, list):
        return BoardResult([], 0, exists=payload is not None)
    jobs = []
    for item in payload:
        categories = item.get("categories") or {}
        commitment = categories.get("commitment")
        kind = title_kind(
            item.get("text") or "",
            intern_hint="intern" in (commitment or "").casefold(),
        )
        if kind is None:
            continue
        # Lever's ISO ``country`` belongs to the primary location.
        country = item.get("country")
        places = with_country(
            parse_places([categories.get("location")], known_country=country), country
        )
        places += parse_places(categories.get("allLocations") or [])
        sections = [item.get("descriptionPlain") or ""]
        for block in item.get("lists") or []:
            sections.append(
                f"{block.get('text', '')}\n{html_to_markdown(block.get('content')) or ''}"
            )
        sections.append(item.get("additionalPlain") or "")
        job = _job(
            board,
            job_id=str(item["id"]),
            url=item.get("hostedUrl") or "",
            title=item.get("text") or "",
            company=None,
            places=places,
            posted=item.get("createdAt"),
            description="\n\n".join(s.strip() for s in sections if s and s.strip()) or None,
            mode=source_work_mode(item.get("workplaceType")),
        )
        if job is not None and job.source_url:
            jobs.append(job)
    return BoardResult(jobs, len(payload))


# --------------------------------------------------------------------------- Ashby

ASHBY_API = "https://api.ashbyhq.com/posting-api/job-board/{token}"


def _ashby_places(address: dict | None, text: str | None) -> list[Location]:
    """Ashby's structured postal address, falling back to its display text."""
    postal = (address or {}).get("postalAddress") or {}
    if any(postal.get(key) for key in ("addressLocality", "addressRegion", "addressCountry")):
        return [
            resolve_location(
                city=postal.get("addressLocality"),
                region=postal.get("addressRegion"),
                country=postal.get("addressCountry"),
                text=text,
            )
        ]
    return parse_places([text])


def _ashby_work_mode(item: dict) -> WorkMode | None:
    """Ashby's ``workplaceType``; older boards only set ``isRemote``."""
    mode = source_work_mode(item.get("workplaceType"))
    if mode is None and item.get("isRemote") is True:
        return WorkMode.REMOTE
    return mode


def fetch_ashby(board: Board, get: HttpGet, scope: Scope) -> BoardResult:
    payload = get(ASHBY_API.format(token=board.token))
    if payload is None:
        return BoardResult([], 0, exists=False)
    listed = payload.get("jobs") or []
    jobs = []
    for item in listed:
        if item.get("isListed") is False:
            continue
        kind = title_kind(
            item.get("title") or "",
            intern_hint=item.get("employmentType") == "Intern",
        )
        if kind is None:
            continue
        places = _ashby_places(item.get("address"), item.get("location"))
        for secondary in item.get("secondaryLocations") or []:
            places += _ashby_places(secondary.get("address"), secondary.get("location"))
        job = _job(
            board,
            job_id=str(item["id"]),
            url=item.get("jobUrl") or "",
            title=item.get("title") or "",
            company=None,
            places=places,
            posted=item.get("publishedAt"),
            description=html_to_markdown(item.get("descriptionHtml"))
            or item.get("descriptionPlain"),
            mode=_ashby_work_mode(item),
        )
        if job is not None and job.source_url:
            jobs.append(job)
    return BoardResult(jobs, len(listed))


FETCHERS = {
    "greenhouse": fetch_greenhouse,
    "lever": fetch_lever,
    "ashby": fetch_ashby,
}
