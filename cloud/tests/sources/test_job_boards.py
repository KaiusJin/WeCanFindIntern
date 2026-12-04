from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from cloud.config import DEFAULT_BOARDS_PATH
from cloud.location import is_remote_location
from cloud.sources.job_boards import (
    Board,
    board_from_url,
    collect_ats_jobs,
    load_boards,
)
from cloud.sources.job_boards.boards import boards_from_listings, save_boards
from cloud.sources.job_boards.providers import (
    Scope,
    fetch_ashby,
    fetch_greenhouse,
    fetch_lever,
)
from cloud.sources.job_boards.relevance import title_kind
from wecanfindintern.domain.normalized_job import WorkMode

# ----------------------------------------------------------------------------- boards


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://job-boards.greenhouse.io/stripe/jobs/123", ("greenhouse", "stripe")),
        ("https://boards.greenhouse.io/embed/job_app?for=figma&token=1", ("greenhouse", "figma")),
        ("https://jobs.lever.co/palantir/6ed7-abc/apply", ("lever", "palantir")),
        ("https://jobs.eu.lever.co/mistral/abc", ("lever", "mistral")),
        ("https://jobs.ashbyhq.com/openai/8fb1/application", ("ashby", "openai")),
        ("https://careers.example.com/jobs?gh_jid=1", None),
        (
            "https://acme.wd5.myworkdayjobs.com/en-US/External/job/1",
            ("workday", "acme.wd5.myworkdayjobs.com/acme/External"),
        ),
        (
            "https://Intel.wd1.myworkdayjobs.com/External/job/Santa-Clara/x_R1",
            ("workday", "intel.wd1.myworkdayjobs.com/intel/External"),
        ),
        (
            "https://wd5.myworkdaysite.com/en-US/recruiting/nvidia/NVIDIASite/job/x",
            ("workday", "wd5.myworkdaysite.com/nvidia/NVIDIASite"),
        ),
        (None, None),
    ],
)
def test_board_from_url(url, expected):
    board = board_from_url(url)
    assert (board and (board.provider, board.token)) == expected


def test_registry_round_trip_merges_case_insensitively(tmp_path: Path):
    listings = [
        {"url": "https://jobs.ashbyhq.com/OpenAI/1", "company_name": "OpenAI"},
        {"url": "https://jobs.ashbyhq.com/openai/2", "company_name": ""},
        {"url": "https://jobs.lever.co/acme/3", "company_name": "Acme"},
        {"url": "https://example.com/careers", "company_name": "Nope"},
    ]
    path = tmp_path / "boards.json"
    save_boards(path, boards_from_listings(listings), note="test")
    boards = load_boards(path)
    assert [(b.provider, b.token, b.company) for b in boards] == [
        ("ashby", "OpenAI", "OpenAI"),
        ("lever", "acme", "Acme"),
    ]


def test_committed_registry_is_valid():
    if not DEFAULT_BOARDS_PATH.exists():
        pytest.skip("local fallback job_boards.json is not tracked in git")
    boards = load_boards(DEFAULT_BOARDS_PATH)
    assert len(boards) > 100
    assert {b.provider for b in boards} == {"greenhouse", "lever", "ashby"}


# ----------------------------------------------------------------------------- relevance


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Software Engineer Intern (Summer 2027)", "internship"),
        ("Data Scientist Co-op", "internship"),
        ("Machine Learning Research Intern", "internship"),
        ("Mechanical Engineering Intern", None),
        ("Marketing Intern", None),
        ("New Market Launch Intern (MBA), AI", None),
        ("Senior Software Engineer", None),
        ("Software Engineer, New Grad", None),
        ("Entry-Level Software Engineer", None),
        ("Junior Software Engineer", None),
        ("Internal Tools Engineer", None),
    ],
)
def test_title_kind(title, expected):
    assert title_kind(title) == expected


def test_title_kind_uses_provider_intern_hint():
    assert title_kind("Backend Engineer", intern_hint=True) == "internship"


# ----------------------------------------------------------------------------- providers


class FakeGet:
    def __init__(self, routes: dict[str, object]):
        self.routes = routes
        self.calls: list[str] = []

    def __call__(self, url, params=None, json=None):
        self.calls.append(url)
        route = self.routes.get(url)
        if callable(route):
            return route(json)
        return route


def test_greenhouse_fetches_content_only_for_matches():
    base = "https://boards-api.greenhouse.io/v1/boards/acme/jobs"
    get = FakeGet(
        {
            base: {
                "jobs": [
                    {
                        "id": 1,
                        "title": "Software Engineer Intern",
                        "absolute_url": "https://acme.com/j/1",
                        "location": {"name": "Palo Alto, CA"},
                        "first_published": "2026-11-01T10:00:00-04:00",
                        "company_name": "Acme",
                    },
                    {
                        "id": 2,
                        "title": "Account Executive",
                        "absolute_url": "https://acme.com/j/2",
                        "location": {"name": "Palo Alto, CA"},
                    },
                    {
                        "id": 3,
                        "title": "Software Engineer Intern",
                        "absolute_url": "https://acme.com/j/3",
                        "location": {"name": "London, UK"},
                        "offices": [{"name": "London"}],
                    },
                ]
            },
            f"{base}/1": {"content": "&lt;p&gt;Build &lt;b&gt;things&lt;/b&gt;&lt;/p&gt;"},
        }
    )
    result = fetch_greenhouse(Board("greenhouse", "acme"), get, Scope())
    assert result.listed == 3
    assert [job.source_job_id for job in result.jobs] == ["1"]
    job = result.jobs[0]
    assert get.calls == [base, f"{base}/1"]
    assert job.source == "greenhouse"
    assert job.company_name == "Acme"
    assert job.date_posted == date(2026, 11, 1)
    assert "**things**" in job.description
    assert job.location.country_code == "US"


def test_greenhouse_missing_board():
    assert fetch_greenhouse(Board("greenhouse", "gone"), FakeGet({}), Scope()).exists is False


def test_lever_uses_country_and_commitment():
    url = "https://api.lever.co/v0/postings/acme"
    get = FakeGet(
        {
            url: [
                {
                    "id": "a",
                    "text": "Backend Engineer",
                    "hostedUrl": "https://jobs.lever.co/acme/a",
                    "categories": {"commitment": "Intern", "location": "Waterloo"},
                    "country": "CA",
                    "createdAt": 1793000000000,
                    "descriptionPlain": "About",
                    "lists": [{"text": "You will", "content": "<li>ship</li>"}],
                },
                {
                    "id": "b",
                    "text": "Backend Engineer",
                    "hostedUrl": "https://jobs.lever.co/acme/b",
                    "categories": {"commitment": "Full-time", "location": "Waterloo"},
                    "country": "CA",
                },
            ]
        }
    )
    result = fetch_lever(Board("lever", "acme", "Acme Co"), get, Scope())
    assert [job.source_job_id for job in result.jobs] == ["a"]
    job = result.jobs[0]
    assert job.company_name == "Acme Co"
    assert job.location.country_code == "CA"
    assert "You will" in job.description and "ship" in job.description


def test_lever_structured_country_keeps_an_unrecognized_place():
    url = "https://api.lever.co/v0/postings/acme"
    get = FakeGet(
        {
            url: [
                {
                    "id": "a",
                    "text": "Software Engineer Intern",
                    "hostedUrl": "https://jobs.lever.co/acme/a",
                    "categories": {"location": "HQ"},
                    "country": "US",
                },
                {
                    "id": "b",
                    "text": "Software Engineer Intern",
                    "hostedUrl": "https://jobs.lever.co/acme/b",
                    "categories": {"location": "Berlin"},
                    "country": "DE",
                    "workplaceType": "remote",
                },
            ]
        }
    )
    result = fetch_lever(Board("lever", "acme"), get, Scope())
    assert [job.location.country_code for job in result.jobs] == ["US", None]
    assert is_remote_location(result.jobs[1].location)
    assert result.jobs[1].work_mode is WorkMode.REMOTE
    assert result.jobs[0].work_mode is None


def test_ashby_secondary_location_and_unlisted():
    url = "https://api.ashbyhq.com/posting-api/job-board/acme"
    get = FakeGet(
        {
            url: {
                "jobs": [
                    {
                        "id": "x",
                        "title": "Data Engineer",
                        "employmentType": "Intern",
                        "isListed": True,
                        "jobUrl": "https://jobs.ashbyhq.com/acme/x",
                        "publishedAt": "2026-11-05T02:20:02.702+00:00",
                        "location": "London",
                        "address": {"postalAddress": {"addressCountry": "United Kingdom"}},
                        "secondaryLocations": [
                            {
                                "location": "Toronto",
                                "address": {
                                    "postalAddress": {
                                        "addressLocality": "Toronto",
                                        "addressRegion": "Ontario",
                                        "addressCountry": "Canada",
                                    }
                                },
                            }
                        ],
                        "descriptionHtml": "<p>Pipelines</p>",
                    },
                    {
                        "id": "y",
                        "title": "Data Engineer Intern",
                        "isListed": False,
                        "jobUrl": "https://jobs.ashbyhq.com/acme/y",
                        "location": "Toronto",
                    },
                ]
            }
        }
    )
    result = fetch_ashby(Board("ashby", "acme", "Acme"), get, Scope())
    assert [job.source_job_id for job in result.jobs] == ["x"]
    assert (
        result.jobs[0].location.city,
        result.jobs[0].location.region_code,
        result.jobs[0].location.country_code,
    ) == ("Toronto", "ON", "CA")
    assert result.jobs[0].description == "Pipelines"


# ----------------------------------------------------------------------------- collector


class FakeResponse:
    def __init__(self, status: int, payload=None):
        self.status_code = status
        self._payload = payload
        self.headers = {}

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, script: dict[str, list[FakeResponse]]):
        self.script = script

    def get(self, url, params=None, timeout=None):
        queue = self.script[url]
        return queue.pop(0) if len(queue) > 1 else queue[0]

    def post(self, url, params=None, json=None, timeout=None):
        return self.get(url, params=params, timeout=timeout)


def test_collector_retries_isolates_failures_and_dedupes():
    ok_board = "https://api.ashbyhq.com/posting-api/job-board/good"
    job = {
        "id": "1",
        "title": "Software Engineer Intern",
        "jobUrl": "https://jobs.ashbyhq.com/good/1",
        "location": "Toronto, ON",
    }
    script = {
        ok_board: [FakeResponse(429), FakeResponse(200, {"jobs": [job, job]})],
        "https://api.ashbyhq.com/posting-api/job-board/broken": [FakeResponse(403)],
        "https://api.ashbyhq.com/posting-api/job-board/gone": [FakeResponse(404)],
    }
    sleeps: list[float] = []
    result = collect_ats_jobs(
        [Board("ashby", "good"), Board("ashby", "broken"), Board("ashby", "gone")],
        concurrency=1,
        session_factory=lambda: FakeSession(script),
        sleep=sleeps.append,
    )
    assert [j.source_job_id for j in result.jobs] == ["1"]
    assert result.stats["boards_ok"] == 1
    assert result.stats["boards_failed"] == 1
    assert result.missing_boards == ["ashby:gone"]
    assert len(sleeps) == 1  # one backoff for the 429


def test_collector_gives_up_on_a_board_after_bounded_retries():
    url = "https://api.ashbyhq.com/posting-api/job-board/flaky"
    result = collect_ats_jobs(
        [Board("ashby", "flaky")],
        concurrency=1,
        session_factory=lambda: FakeSession({url: [FakeResponse(503)]}),
        sleep=lambda _: None,
    )
    assert result.stats["boards_failed"] == 1
    assert "gave up" in result.failed_boards[0]


def test_registry_file_shape(tmp_path: Path):
    path = tmp_path / "b.json"
    path.write_text(
        json.dumps(
            {
                "boards": [
                    {"provider": "smartrecruiters", "token": "x"},
                    {"provider": "lever", "token": " acme "},
                ]
            }
        )
    )
    assert load_boards(path) == [Board("lever", "acme", None)]


def test_rate_limit_never_fails_a_board_only_defers_it_to_the_deadline():
    url = "https://boards-api.greenhouse.io/v1/boards/acme/jobs"
    now = [0.0]

    def sleep(seconds):
        now[0] += seconds

    result = collect_ats_jobs(
        [Board("greenhouse", "acme")],
        session_factory=lambda: FakeSession({url: [FakeResponse(429)]}),
        sleep=sleep,
        clock=lambda: now[0],
        deadline=1_000.0,
    )
    assert result.stats["boards_failed"] == 0
    assert result.stats["boards_skipped_deadline"] == 1
    assert result.stats["rate_limited"] >= 4  # walked the cooldown ladder, never gave up


def _getter_with(responses):
    from collections import Counter

    from cloud.sources.job_boards.collector import _http_getter

    now, waits = [0.0], []

    def sleep(seconds):
        waits.append(seconds)
        now[0] += seconds

    session = SimpleNamespace(get=lambda url, params=None, timeout=None: responses.pop(0))
    get = _http_getter(
        session,
        sleep=sleep,
        clock=lambda: now[0],
        deadline=None,
        min_interval=0.0,
        stats=Counter(),
    )
    return get, waits


def test_cooldown_is_short_and_relaxes_after_each_success(monkeypatch):
    monkeypatch.setattr("cloud.sources.job_boards.collector.random.uniform", lambda a, b: 1.0)
    ok = FakeResponse(200, {"ok": True})
    get, waits = _getter_with(
        [FakeResponse(429), FakeResponse(429), FakeResponse(429), ok, FakeResponse(429), ok]
    )
    assert get("u") == {"ok": True}
    assert waits == [5, 10, 20]  # ladder
    assert get("u") == {"ok": True}
    assert waits[-1] == 20  # next would have been 30; one success stepped it down


def test_retry_after_header_wins_over_the_ladder(monkeypatch):
    monkeypatch.setattr("cloud.sources.job_boards.collector.random.uniform", lambda a, b: 1.0)
    limited, huge = FakeResponse(429), FakeResponse(429)
    limited.headers["Retry-After"] = "3"
    huge.headers["Retry-After"] = "9999"
    get, waits = _getter_with([limited, huge, FakeResponse(200, {})])
    assert get("u") == {}
    assert waits == [3, 60]  # honoured, capped at RETRY_AFTER_MAX_SECONDS


# ----------------------------------------------------------------------------- stapply + discovery


def test_stapply_rows_backfill_other_sources_and_discover_self_polled_boards():
    from cloud.sources.job_boards.stapply import rows_to_jobs

    rows = [
        {
            "ats_type": "oracle",
            "ats_id": "77",
            "company": "Acme Bank",
            "title": "Software Engineer Intern",
            "url": "https://acme.oraclecloud.com/job/77",
            "apply_url": None,
            "country_iso": "US",
            "location": "Charlotte, NC, US",
            "posted_at": "2026-11-01T00:00:00",
            "description": "<p>Build</p>",
            "is_remote": False,
        },
        {
            "ats_type": "icims",
            "ats_id": "9",
            "company": "Acme",
            "title": "Marketing Intern",
            "url": "https://careers-acme.icims.com/jobs/9",
            "country_iso": "US",
        },
        {
            "ats_type": "tiktok",
            "ats_id": "5",
            "company": "TikTok",
            "title": "Data Science Intern",
            "url": "https://lifeattiktok.com/search/5",
            "country_iso": "GB",
            "location": "London",
        },
        {
            "ats_type": "greenhouse",
            "ats_id": "1",
            "company": "Waymo",
            "title": "Software Engineer Intern",
            "url": "https://job-boards.greenhouse.io/waymo/jobs/1",
        },
    ]
    result = rows_to_jobs(rows)
    assert [(job.source, job.source_job_id) for job in result.jobs] == [("oracle", "77")]
    job = result.jobs[0]
    assert job.description == "Build"
    assert job.date_posted == date(2026, 11, 1)
    assert job.location.country_code == "US"
    assert [(b.provider, b.token) for b in result.boards] == [("greenhouse", "waymo")]
    assert result.stats["rejected_title"] == 1
    assert result.stats["rejected_location"] == 1


def test_stapply_query_filters_countries_and_staleness():
    from cloud.sources.job_boards.stapply import stapply_query

    sql, params = stapply_query(Scope(), source="x.parquet")
    assert "is_stale" in sql and "country_iso IN (?, ?)" in sql
    assert params[:3] == ["x.parquet", "CA", "US"]


def test_greenhouse_embed_candidates():
    from cloud.sources.job_boards.boards import greenhouse_embed_candidates

    assert greenhouse_embed_candidates("https://careers.withwaymo.com/jobs?gh_jid=81") == (
        "81",
        ["withwaymo", "waymo"],
    )
    job_id, candidates = greenhouse_embed_candidates(
        "https://app.careerpuck.com/job-board/lyft/job/87?gh_jid=87"
    )
    assert job_id == "87" and "lyft" in candidates
    assert greenhouse_embed_candidates("https://example.com/jobs/1") is None


def test_catalog_carries_per_source_caps():
    from cloud.planning.collection_catalog import (
        expand_collection_catalog,
    )

    plans = expand_collection_catalog(
        {
            "sites": ["indeed", "linkedin"],
            "locations": [{"country_code": "US"}],
            "keyword_groups": [{"domain": "cs", "keywords": ["software engineer intern"]}],
            "defaults": {
                "max_results_per_source": 40,
                "max_results_by_source": {"indeed": 1000},
                "page_size_by_source": {"indeed": 1000},
            },
        }
    )
    assert plans[0]["max_results_per_source"] == 40
    assert plans[0]["max_results_by_source"] == {"indeed": 1000}
    assert plans[0]["page_size_by_source"] == {"indeed": 1000}


# ----------------------------------------------------------------------------- simplify


SIMPLIFY_ROWS = [
    {
        "id": "a",
        "company_name": "Acme",
        "title": "Software Engineer Intern",
        "active": True,
        "is_visible": True,
        "category": "Software",
        "locations": ["Austin, TX"],
        "url": "https://job-boards.greenhouse.io/acme/jobs/111",
        "date_posted": 1793000000,
    },
    {
        "id": "b",
        "company_name": "Bolt",
        "title": "Research Intern",
        "active": True,
        "category": "AI/ML/Data",
        "locations": ["Toronto, ON"],
        "url": "https://bolt.example.com/careers/222",
    },
    {
        "id": "c",
        "company_name": "Gone",
        "title": "Software Engineer Intern",
        "active": False,
        "locations": ["NYC"],
        "url": "https://jobs.lever.co/gone/x",
    },
    {
        "id": "d",
        "company_name": "Euro",
        "title": "Data Science Intern",
        "active": True,
        "category": "AI/ML/Data",
        "locations": ["London, UK"],
        "url": "https://euro.example.com/1",
    },
    {
        "id": "e",
        "company_name": "Shop",
        "title": "Store Associate Intern",
        "active": True,
        "category": "Other",
        "locations": ["Austin, TX"],
        "url": "https://shop.example.com/1",
    },
]


def test_simplify_parse_scope_and_discovery():
    from cloud.sources.job_boards.simplify import parse_listings

    listings, boards, stats = parse_listings({"internships": SIMPLIFY_ROWS}, Scope())
    assert [item.listing_id for item in listings] == ["a", "b"]
    assert listings[1].location.city == "Toronto"
    # Inactive postings still reveal a board worth polling.
    assert [(b.provider, b.token) for b in boards] == [("greenhouse", "acme"), ("lever", "gone")]
    assert stats["out_of_scope_location"] == 1


def test_simplify_coverage_and_gap_fill():
    from cloud.sources.job_boards.simplify import (
        coverage_report,
        gap_fill_jobs,
        parse_listings,
    )
    from wecanfindintern.domain.normalized_job import NormalizedJob

    listings, _, _ = parse_listings({"internships": SIMPLIFY_ROWS}, Scope())
    collected = [
        NormalizedJob(
            source_fingerprint="x",
            source="greenhouse",
            source_job_id="111",
            source_url="https://job-boards.greenhouse.io/acme/jobs/111",
            title="Software Engineer Intern",
            company_name="Acme",
            raw={},
        )
    ]
    report = coverage_report(listings, collected)
    assert (report["reference"], report["covered"], report["recall"]) == (2, 1, 0.5)
    assert report["by_platform"]["greenhouse"]["recall"] == 1.0
    assert report["missed_sample"][0]["company"] == "Bolt"
    fill = gap_fill_jobs(listings, collected)
    assert [(job.source, job.source_job_id) for job in fill] == [("simplify", "b")]
    assert fill[0].location.country_code == "CA"


def test_simplify_matches_by_company_and_title_when_ids_differ():
    from cloud.sources.job_boards.simplify import (
        coverage_report,
        parse_listings,
    )
    from wecanfindintern.domain.normalized_job import NormalizedJob

    listings, _, _ = parse_listings({"internships": SIMPLIFY_ROWS[1:2]}, Scope())
    collected = [
        NormalizedJob(
            source_fingerprint="y",
            source="indeed",
            source_url="https://indeed/1",
            title="Research Intern - Summer 2027",
            company_name="Bolt Inc.",
            raw={},
        )
    ]
    assert coverage_report(listings, collected)["covered"] == 1


def test_resolve_greenhouse_embeds_confirms_token():
    from cloud.sources.job_boards.simplify import resolve_greenhouse_embeds

    seen = []

    def status(url):
        seen.append(url)
        return 200 if "/boards/waymo/" in url else 404

    boards = resolve_greenhouse_embeds(
        [
            ("https://careers.withwaymo.com/jobs?gh_jid=81", "Waymo"),
            ("https://careers.withwaymo.com/jobs?gh_jid=82", "Waymo"),
        ],
        status,
    )
    assert [(b.token, b.company) for b in boards] == [("waymo", "Waymo")]
    assert len(seen) == 2  # second URL on the same host is not re-resolved


def test_build_source_monitor_groups_collectors():
    from cloud.ops.monitor import build_source_monitor
    from wecanfindintern.domain.normalized_job import NormalizedJob

    jobs = [
        NormalizedJob(source_fingerprint="1", source="workday", source_url="u1", title="t", raw={}),
        NormalizedJob(
            source_fingerprint="2",
            source="oracle",
            source_url="u2",
            title="t",
            raw={"via": "stapply"},
        ),
        NormalizedJob(source_fingerprint="3", source="indeed", source_url="u3", title="t", raw={}),
    ]
    monitor = build_source_monitor(jobs, [])
    assert monitor == {
        "sources": {"ats_workday": {"jobs": 1}, "indeed": {"jobs": 1}, "stapply": {"jobs": 1}}
    }


def test_final_job_counts_use_the_same_collector_names():
    from cloud.ops.monitor import source_group
    from wecanfindintern.domain.normalized_job import NormalizedJob

    job = NormalizedJob(
        source_fingerprint="1", source="oracle", source_url="u", title="t", raw={"via": "stapply"}
    )
    assert source_group(job) == "stapply"
    gap = NormalizedJob(
        source_fingerprint="2",
        source="simplify",
        source_url="u",
        title="t",
        raw={"via": "simplify"},
    )
    assert source_group(gap) == "simplify"


@pytest.mark.parametrize(
    ("item", "expected"),
    [
        ({"workplaceType": "Hybrid", "isRemote": True}, WorkMode.HYBRID),
        ({"workplaceType": "OnSite"}, WorkMode.ONSITE),
        ({"isRemote": True}, WorkMode.REMOTE),
        ({"isRemote": False}, None),
    ],
)
def test_ashby_work_mode_prefers_workplace_type(item, expected):
    from cloud.sources.job_boards.providers import _ashby_work_mode

    assert _ashby_work_mode(item) is expected


@pytest.mark.parametrize(
    ("row", "mode", "remote_kept"),
    [
        ({"workplace_type": "hybrid", "is_remote": True}, WorkMode.HYBRID, False),
        ({"workplace_type": "remote"}, WorkMode.REMOTE, True),
        ({"workplace_type": "onsite_or_remote", "is_remote": True}, None, True),
        ({"workplace_type": None, "is_remote": True}, WorkMode.REMOTE, True),
        ({"workplace_type": "onsite", "is_remote": False}, WorkMode.ONSITE, False),
    ],
)
def test_stapply_work_mode_and_remote_place(row, mode, remote_kept):
    from cloud.sources.job_boards.stapply import rows_to_jobs

    base = {
        "ats_type": "oracle",
        "ats_id": "1",
        "company": "Acme",
        "title": "Software Engineer Intern",
        "url": "https://acme.oraclecloud.com/job/1",
        "country_iso": "DE",
        "location": "Berlin, Germany",
    }
    jobs = rows_to_jobs([{**base, **row}]).jobs
    assert bool(jobs) is remote_kept
    if jobs:
        assert jobs[0].work_mode is mode
        assert is_remote_location(jobs[0].location)
