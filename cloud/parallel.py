"""Parallel campaign: plan → discover → many collector shards → one publish step.

GitHub Actions runs each step as its own job (see ``.github/workflows/cloud-jobs.yml``):

- ``plan``      reads the database once: sweep window and the LinkedIn IDs seen in
               the last 24 h (shards discard them); emits the LinkedIn matrix.
- ``discover``  merges the board registry with SimplifyJobs and Stapply, keeps the
               Stapply jobs, and emits the Workday matrix (one shard per pod).
- ``collect``   one shard: ``indeed``, ``linkedin`` (one search term in one country),
               ``boards`` (Greenhouse/Lever/Ashby) or ``workday`` (one pod group).
               Shards never touch the database or any secret, and each runner has
               its own egress IP, so LinkedIn and Workday limits apply per shard.
- ``collect linkedin-details`` runs after the LinkedIn shards and retries the JD of
               every LinkedIn job they returned without one (same waits and budget).
- ``merge``     combines every collector artifact (best record per fingerprint) and
               lists missing shards; runs even when collectors failed.
- ``gap-fill``  (``simplify-gap-fill`` job) measures SimplifyJobs coverage, adds the
               listings nobody collected and fetches their JDs.
- ``publish``   (``python -m cloud.run --from-artifacts DIR``) dedupes and persists,
               archives jobs older than four months, publishes the feed and writes
               the ops report. It runs without the gap-fill artifact if that job
               failed (soft failure). A missing collector shard is a hard failure.

Usage: ``python -m cloud.parallel {plan,discover} OUT``,
``python -m cloud.parallel merge ARTIFACTS OUT``,
``python -m cloud.parallel gap-fill MERGED OUT`` and
``python -m cloud.parallel collect KIND [SHARD] --plan DIR [--discover DIR] --out OUT``.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import gzip
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from cloud.config import DEFAULT_PLAN_PATH
from cloud.console import log
from cloud.planning.collection_catalog import expand_collection_catalog
from cloud.planning.sweep import collection_hours_window
from cloud.sources.job_boards.boards import load_boards, save_boards
from cloud.sources.job_boards.providers import Scope
from cloud.sources.job_boards.simplify import SimplifyListing
from cloud.sources.job_boards.stage import discover_boards, job_board_settings, poll_boards
from cloud.sources.jobspy.stage import _record_score, collect_queries, hydrate_linkedin_descriptions
from wecanfindintern.domain.location import Location
from wecanfindintern.domain.normalized_job import NormalizedJob

# --------------------------------------------------------------------------- artifacts


def slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")


def write_jobs(path: Path, jobs: list[NormalizedJob]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        for job in jobs:
            handle.write(job.model_dump_json() + "\n")


def read_jobs(path: Path) -> list[NormalizedJob]:
    if not path.exists():
        return []
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return [NormalizedJob.model_validate_json(line) for line in handle if line.strip()]


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, default=str, indent=1), encoding="utf-8")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def set_output(name: str, value: Any) -> None:
    """Expose a value to later jobs (GitHub step output); printed when run locally."""
    text = json.dumps(value, separators=(",", ":"))
    target = os.getenv("GITHUB_OUTPUT")
    if target:
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(f"{name}={text}\n")
    else:
        print(f"{name}={text}")


def _load_config(config_path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    return expand_collection_catalog(raw), raw.get("defaults", {}) if isinstance(raw, dict) else {}


# --------------------------------------------------------------------------- plan


def linkedin_shard_key(definition: dict[str, Any]) -> str:
    """``<country>-<search term>``, e.g. ``us-software-engineer-intern``."""
    country = str(definition.get("country_code", "")).casefold()
    return slug(f"{country} {definition['query']['search_term']}")


def linkedin_shards(definitions: list[dict[str, Any]]) -> list[dict[str, str]]:
    """One LinkedIn shard per search term and country."""
    shards: dict[str, dict[str, str]] = {}
    for definition in definitions:
        if definition.get("enabled", True) and "linkedin" in definition["sites"]:
            query = definition["query"]
            shards.setdefault(
                linkedin_shard_key(definition),
                {
                    "term": query["search_term"],
                    "country": str(definition.get("country_code", "")),
                },
            )
    return [{"shard": key, **value} for key, value in sorted(shards.items())]


def plan(out: Path, config_path: Path = DEFAULT_PLAN_PATH) -> dict[str, Any]:
    definitions, defaults = _load_config(config_path)
    recent_hours = int(os.getenv("WCFI_COLLECTION_RECENT_HOURS", defaults.get("recent_hours", 48)))
    full_every = int(
        os.getenv("WCFI_COLLECTION_FULL_SWEEP_EVERY", defaults.get("full_sweep_every", 30))
    )
    seen_window = int(defaults.get("linkedin_seen_window_seconds", 86_400))
    completed, seen = 0, []
    url = os.getenv("DATABASE_URL")
    if url:
        import psycopg

        with psycopg.connect(url, autocommit=True) as db:
            db.execute("SET default_transaction_read_only = on")
            completed = db.execute(
                """
                SELECT count(*) FROM ingestion_runs
                WHERE query->>'campaign' = %s AND query ? 'sweep_number' AND status IN (1, 2)
                """,
                (config_path.name,),
            ).fetchone()[0]
            # LinkedIn IDs already collected in the window: shards discard them
            # outright (ID only; a changed card is not re-collected inside the window).
            since = datetime.now(UTC) - timedelta(seconds=seen_window)
            seen = [
                row[0]
                for row in db.execute(
                    """
                    SELECT encode(source_fingerprint, 'hex') FROM job_sources
                    WHERE source = 'linkedin' AND last_seen_at >= %s
                    """,
                    (since,),
                ).fetchall()
            ]
    hours_old = collection_hours_window(
        int(completed), recent_hours=recent_hours, full_sweep_every=full_every
    )
    data = {
        "created_at": datetime.now(UTC).isoformat(),
        "sweep_number": int(completed) + 1,
        "sweep_mode": "full" if hours_old is None else f"recent-{hours_old}h",
        "hours_old": hours_old,
        "plan_count": len(definitions),
        "linkedin": linkedin_shards(definitions),
        "seen_linkedin": seen,
    }
    write_json(out / "plan.json", data)
    set_output("linkedin", data["linkedin"])
    log(
        f"Plan: sweep #{data['sweep_number']} ({data['sweep_mode']}), "
        f"{len(data['linkedin'])} LinkedIn shards, "
        f"{len(seen)} LinkedIn IDs seen in the last {seen_window // 3600} h"
    )
    return data


# --------------------------------------------------------------------------- discover


def _listing_to_dict(listing: SimplifyListing) -> dict[str, Any]:
    return {**dataclasses.asdict(listing), "location": listing.location.model_dump()}


def _listing_from_dict(data: dict[str, Any]) -> SimplifyListing:
    fields = {field.name for field in dataclasses.fields(SimplifyListing)}
    values = {key: value for key, value in data.items() if key in fields}
    return SimplifyListing(**{**values, "location": Location.model_validate(values["location"])})


def discover(out: Path, config_path: Path = DEFAULT_PLAN_PATH) -> dict[str, Any]:
    _, defaults = _load_config(config_path)
    settings = job_board_settings(defaults)
    scope = Scope()
    started = time.monotonic()
    if settings["enabled"]:
        found = asyncio.run(discover_boards(config_path, settings, scope))
        boards, stapply_jobs, listings, stats = (
            found.boards,
            found.stapply_jobs,
            found.simplify_listings,
            found.stats,
        )
    else:
        boards, stapply_jobs, listings, stats = [], [], [], {}
    out.mkdir(parents=True, exist_ok=True)
    save_boards(out / "boards.json", boards, note="Boards for this run (registry + discovery).")
    write_jobs(out / "stapply.jsonl.gz", stapply_jobs)
    write_json(out / "simplify.json", [_listing_to_dict(item) for item in listings])
    shards = [{"shard": "csc"}]
    data = {"stats": stats, "workday": shards, "seconds": round(time.monotonic() - started)}
    write_json(out / "discover.json", data)
    set_output("workday", shards)
    log(
        f"Discover: {len(boards)} boards, {len(stapply_jobs)} Stapply jobs, "
        f"{len(listings)} SimplifyJobs listings, Workday shards {[s['shard'] for s in shards]}"
    )
    return data


# --------------------------------------------------------------------------- collect


def _definitions_for(definitions: list[dict[str, Any]], source: str, shard: str | None):
    selected = []
    for definition in definitions:
        if not definition.get("enabled", True) or source not in definition["sites"]:
            continue
        if shard is not None and linkedin_shard_key(definition) != shard:
            continue
        selected.append({**definition, "sites": [source]})
    return selected


def collect(
    kind: str,
    shard: str,
    *,
    plan_dir: Path,
    discover_dir: Path | None,
    out: Path,
    config_path: Path = DEFAULT_PLAN_PATH,
    inputs: Path | None = None,
) -> dict[str, Any]:
    definitions, defaults = _load_config(config_path)
    started = time.monotonic()
    plan_data = read_json(plan_dir / "plan.json")
    jobs: list[NormalizedJob] = []
    failures: list[str] = []
    stats: dict[str, int] = {}

    if kind in {"indeed", "linkedin"}:
        selected = _definitions_for(definitions, kind, shard if kind == "linkedin" else None)
        # LinkedIn waits out every 429 instead of giving up, so the shard needs a
        # budget below the job timeout: list pages get 60% of it, details the rest.
        budget = float(defaults.get("linkedin_shard_budget_seconds", 2700))
        list_deadline = started + 0.6 * budget if kind == "linkedin" else None
        detail_deadline = started + budget
        jobs, failures, query_stats = asyncio.run(
            collect_queries(
                selected,
                concurrency=4,
                max_retries=int(defaults.get("max_attempts", 3)),
                defer_linkedin_descriptions=kind == "linkedin",
                hours_old_override=plan_data["hours_old"],
                deadline=list_deadline,
            )
        )
        stats.update(query_stats)
        if kind == "linkedin":
            seen = frozenset(plan_data.get("seen_linkedin") or [])
            kept = [job for job in jobs if job.source_fingerprint not in seen]
            stats["linkedin_discarded_seen"] = len(jobs) - len(kept)
            jobs, detail_stats = asyncio.run(
                hydrate_linkedin_descriptions(
                    kept,
                    None,
                    ttl_seconds=0,
                    concurrency=int(defaults.get("linkedin_detail_concurrency", 4)),
                    deadline=detail_deadline,
                )
            )
            stats.update(detail_stats)
    elif kind == "linkedin-details":
        # Retry step between the LinkedIn shards and publish: fetch the JD of every
        # LinkedIn job a shard could not describe, with the same never-give-up waits.
        if inputs is None:
            raise ValueError("linkedin-details needs --inputs")
        pending: dict[str, NormalizedJob] = {}
        for path in sorted(inputs.rglob("jobs.jsonl.gz")):
            for job in read_jobs(path):
                if job.source == "linkedin" and not job.description:
                    pending.setdefault(job.source_fingerprint, job)
        budget = float(defaults.get("linkedin_details_budget_seconds", 2700))
        jobs, detail_stats = asyncio.run(
            hydrate_linkedin_descriptions(
                list(pending.values()),
                None,
                ttl_seconds=0,
                concurrency=int(defaults.get("linkedin_detail_concurrency", 4)),
                deadline=started + budget,
            )
        )
        stats["linkedin_retry_pending"] = len(pending)
        stats.update(
            {
                key.replace("linkedin_detail_", "linkedin_retry_detail_"): value
                for key, value in detail_stats.items()
            }
        )
    elif kind == "boards":
        if discover_dir is None:
            raise ValueError("board shards need --discover")
        settings = job_board_settings(defaults)
        scope = Scope()
        boards = load_boards(discover_dir / "boards.json")
        selected_boards = [board for board in boards if board.provider != "workday"]
        budget = float(settings.get("boards_budget_seconds", 900))
        jobs, stats = asyncio.run(
            poll_boards(
                selected_boards,
                scope,
                concurrency=int(settings["concurrency"]),
                budget_seconds=budget,
                failures=failures,
            )
        )
    else:
        raise ValueError(f"unknown shard kind: {kind}")

    name = f"{kind}-{shard}" if shard else kind
    write_jobs(out / "jobs.jsonl.gz", jobs)
    result = {
        "name": name,
        "kind": kind,
        "jobs": len(jobs),
        "seconds": round(time.monotonic() - started),
        # Indeed has no deadline; every other shard stops polling at its budget.
        "budget_seconds": None if kind == "indeed" else round(budget),
        "stats": {key: int(value) for key, value in stats.items()},
        "failures": failures,
    }
    write_json(out / "result.json", result)
    log(f"Shard {name}: {len(jobs)} jobs in {result['seconds']}s, {len(failures)} failures")
    return result


# --------------------------------------------------------------------------- publish


@dataclasses.dataclass
class Collected:
    jobs: list[NormalizedJob]
    failures: list[str]
    hard_failures: list[str]
    query_stats: dict[str, int]
    listings: list[SimplifyListing]
    plan: dict[str, Any]
    shards: dict[str, dict[str, Any]]


def expected_shards(plan_data: dict[str, Any], discover_data: dict[str, Any] | None) -> list[str]:
    names = ["indeed", "boards"] if discover_data is not None else ["indeed"]
    names += [f"linkedin-{item['shard']}" for item in plan_data.get("linkedin", [])]
    if discover_data is not None:
        names += [f"workday-{item['shard']}" for item in discover_data.get("workday", [])]
    return names


def gather_artifacts(root: Path) -> Collected:
    """Merge every shard directory under ``root`` (one artifact per directory)."""
    plan_path = next(root.rglob("plan.json"), None)
    if plan_path is None:
        raise RuntimeError("plan artifact is missing; nothing to publish")
    plan_data = read_json(plan_path)
    discover_path = next(root.rglob("discover.json"), None)
    discover_data = read_json(discover_path) if discover_path else None

    best: dict[str, NormalizedJob] = {}

    def add(items: list[NormalizedJob]) -> None:
        for job in items:
            current = best.get(job.source_fingerprint)
            if current is None or _record_score(job) > _record_score(current):
                best[job.source_fingerprint] = job

    totals: Counter[str] = Counter(retried=0, succeeded=0, failed=0, skipped=0)
    failures: list[str] = []
    hard: list[str] = []
    shards: dict[str, dict[str, Any]] = {}
    for result_path in sorted(root.rglob("result.json")):
        result = read_json(result_path)
        add(read_jobs(result_path.with_name("jobs.jsonl.gz")))
        totals.update(result.get("stats") or {})
        failures.extend(result.get("failures") or [])
        shards[result["name"]] = {
            "kind": result["kind"],
            "jobs": result["jobs"],
            "seconds": result["seconds"],
            "budget_seconds": result.get("budget_seconds"),
            "failures": len(result.get("failures") or []),
            # The shard's own counters and failure messages; query_stats only
            # keeps the sums and ``failures`` the full list.
            "stats": result.get("stats") or {},
            "failure_samples": [str(f)[:300] for f in (result.get("failures") or [])[:25]],
        }
    listings: list[SimplifyListing] = []
    if discover_data is not None:
        totals.update(discover_data.get("stats") or {})
        add(read_jobs(discover_path.with_name("stapply.jsonl.gz")))
        listings = [
            _listing_from_dict(item) for item in read_json(discover_path.with_name("simplify.json"))
        ]
        shards["discover"] = {
            "kind": "discover",
            "jobs": len(listings),
            "seconds": discover_data.get("seconds"),
            "failures": 0,
            "stats": {
                k: v
                for k, v in (discover_data.get("stats") or {}).items()
                if not k.startswith("stapply_kept_")
            },
        }
    else:
        failures.append("discover: artifact missing (SimplifyJobs/Stapply/boards skipped)")
        hard.append(failures[-1])
    for name in expected_shards(plan_data, discover_data):
        if name not in shards:
            failures.append(f"{name}: shard produced no artifact (failed, cancelled or timed out)")
            hard.append(failures[-1])
            shards[name] = {
                "kind": name.split("-", 1)[0],
                "jobs": None,
                "seconds": None,
                "failures": 1,
                "missing": True,
            }
    if plan_data.get("linkedin") and "linkedin-details" not in shards:
        # A retry step: without it the jobs are still published, only some lack a JD.
        failures.append("linkedin-details: retry step produced no artifact")
        shards["linkedin-details"] = {
            "kind": "linkedin-details",
            "jobs": None,
            "seconds": None,
            "failures": 1,
            "missing": True,
        }
    return Collected(
        jobs=sorted(best.values(), key=lambda job: job.source_fingerprint),
        failures=failures,
        hard_failures=hard,
        query_stats=dict(totals),
        listings=listings,
        plan=plan_data,
        shards=dict(sorted(shards.items())),
    )


def merge(root: Path, out: Path) -> dict[str, Any]:
    """``merge`` job: combine every collector artifact under ``root`` into one."""
    started = time.monotonic()
    collected = gather_artifacts(root)
    collected.shards["merge"] = {
        "kind": "merge",
        "jobs": len(collected.jobs),
        "seconds": None,
        "failures": 0,
    }
    write_jobs(out / "merged.jsonl.gz", collected.jobs)
    write_json(out / "simplify.json", [_listing_to_dict(item) for item in collected.listings])
    summary = {
        "failures": collected.failures,
        "hard_failures": collected.hard_failures,
        "query_stats": collected.query_stats,
        "plan": collected.plan,
        "shards": collected.shards,
    }
    collected.shards["merge"]["seconds"] = round(time.monotonic() - started)
    write_json(out / "merged.json", summary)
    log(
        f"Merged {len(collected.jobs)} records from {len(collected.shards) - 1} shards; "
        f"{len(collected.failures)} failures ({len(collected.hard_failures)} hard)"
    )
    return summary


def gap_fill(merged_dir: Path, out: Path, config_path: Path = DEFAULT_PLAN_PATH) -> dict[str, Any]:
    """``simplify-gap-fill`` job: SimplifyJobs coverage, gap-fill jobs and their JDs."""
    from cloud.campaign import simplify_gap_fill

    started = time.monotonic()
    _, defaults = _load_config(config_path)
    jobs = read_jobs(merged_dir / "merged.jsonl.gz")
    listings = [_listing_from_dict(item) for item in read_json(merged_dir / "simplify.json")]
    stats: dict[str, int] = {}
    fill, monitor = simplify_gap_fill(
        jobs,
        listings,
        stats,
        detail_budget_seconds=float(
            (defaults.get("ats") or {}).get("simplify_detail_budget_seconds", 600)
        ),
    )
    write_jobs(out / "gapfill.jsonl.gz", fill)
    summary = {"monitor": monitor, "stats": stats, "seconds": round(time.monotonic() - started)}
    write_json(out / "gapfill.json", summary)
    return summary


@dataclasses.dataclass
class PublishInputs:
    jobs: list[NormalizedJob]
    failures: list[str]
    hard_failures: list[str]
    query_stats: dict[str, int]
    monitor: dict[str, Any]
    plan: dict[str, Any]


def assemble_publish_inputs(root: Path) -> PublishInputs:
    """Merged collector records + the gap-fill step's output when it succeeded.

    Without the gap-fill artifact the run still publishes: coverage is measured
    here (no network) and the missing step is a soft failure.
    """
    merged_path = next(root.rglob("merged.json"), None)
    if merged_path is None:
        raise RuntimeError("merge artifact is missing; nothing to publish")
    summary = read_json(merged_path)
    jobs = read_jobs(merged_path.with_name("merged.jsonl.gz"))
    failures = list(summary.get("failures") or [])
    query_stats = dict(summary.get("query_stats") or {})
    shards = dict(summary.get("shards") or {})
    gapfill_path = next(root.rglob("gapfill.json"), None)
    if gapfill_path is not None:
        gapfill = read_json(gapfill_path)
        fill = read_jobs(gapfill_path.with_name("gapfill.jsonl.gz"))
        monitor = dict(gapfill.get("monitor") or {})
        query_stats.update(gapfill.get("stats") or {})
        shards["simplify-gap-fill"] = {
            "kind": "simplify-gap-fill",
            "jobs": len(fill),
            "seconds": gapfill.get("seconds"),
            "failures": 0,
            "stats": gapfill.get("stats") or {},
        }
    else:
        from cloud.ops.monitor import build_source_monitor

        fill = []
        listings = [
            _listing_from_dict(item) for item in read_json(merged_path.with_name("simplify.json"))
        ]
        monitor = build_source_monitor(jobs, listings)
        failures.append("simplify-gap-fill: step produced no artifact (published without it)")
        shards["simplify-gap-fill"] = {
            "kind": "simplify-gap-fill",
            "jobs": None,
            "seconds": None,
            "failures": 1,
            "missing": True,
        }
    monitor["shards"] = dict(sorted(shards.items()))
    # When the plan job started: the run's end-to-end duration on the ops page.
    monitor["started_at"] = (summary.get("plan") or {}).get("created_at")
    return PublishInputs(
        jobs=[*jobs, *fill],
        failures=failures,
        hard_failures=list(summary.get("hard_failures") or []),
        query_stats=query_stats,
        monitor=monitor,
        plan=summary["plan"],
    )


async def run_from_artifacts(root: Path, batch_size: int, config_path: Path = DEFAULT_PLAN_PATH):
    """``publish`` job: dedupe + persist → archive → feed → ops report (see cloud.run)."""
    from cloud.campaign import SweepInfo, persist_collection
    from wecanfindintern.config import Settings
    from wecanfindintern.db.pool import Database

    start_time = time.monotonic()
    inputs = assemble_publish_inputs(root)
    log(
        f"Publishing {len(inputs.jobs)} records; {len(inputs.failures)} failures "
        f"({len(inputs.hard_failures)} hard)"
    )
    database = Database(Settings.from_env())
    await database.open()
    try:
        plan_data = inputs.plan
        return await persist_collection(
            database,
            config_path=config_path,
            plan_count=plan_data.get("plan_count", 0),
            sweep=SweepInfo(
                plan_data["sweep_number"], plan_data["sweep_mode"], plan_data["hours_old"]
            ),
            normalized_jobs=inputs.jobs,
            failures=inputs.failures,
            hard_failures=inputs.hard_failures,
            query_stats=inputs.query_stats,
            monitor=inputs.monitor,
            batch_size=batch_size,
            start_time=start_time,
        )
    finally:
        await database.close()


# --------------------------------------------------------------------------- fetch-workday


def fetch_workday_from_csc(
    out: Path,
    *,
    remote_dir: str | None = None,
    runner: Any = subprocess.run,
) -> dict[str, Any]:
    """Fetch the latest Workday output from CSC via SSH/SCP, skipping if unchanged.

    Compares ``result.json['finished_at']`` against ``last_fetched.txt`` stored in
    the same directory on CSC. Holds no database or R2 secrets.
    """
    host = os.environ["CSC_SSH_HOST"].strip()
    user = os.environ["CSC_SSH_USER"].strip()
    key = os.environ["CSC_SSH_KEY"]
    known_hosts = os.environ["CSC_KNOWN_HOSTS"]
    workday_dir = (
        remote_dir or os.getenv("CSC_WORKDAY_DIR") or "~/intern-ingestion-pipeline/data/workday"
    ).rstrip("/")

    started = time.monotonic()
    out.mkdir(parents=True, exist_ok=True)
    target = f"{user}@{host}"

    with tempfile.TemporaryDirectory(prefix="csc-ssh-") as tmpdir:
        key_path = Path(tmpdir) / "id_key"
        known_path = Path(tmpdir) / "known_hosts"
        key_path.write_text(key if key.endswith("\n") else key + "\n", encoding="utf-8")
        key_path.chmod(0o600)
        known_path.write_text(
            known_hosts if known_hosts.endswith("\n") else known_hosts + "\n", encoding="utf-8"
        )
        ssh_opts = [
            "-i",
            str(key_path),
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=15",
            "-o",
            f"UserKnownHostsFile={known_path}",
            "-o",
            "StrictHostKeyChecking=yes",
        ]

        res_proc = runner(
            ["ssh", *ssh_opts, target, f"cat {workday_dir}/result.json"],
            capture_output=True,
            text=True,
            check=True,
        )
        csc = json.loads(res_proc.stdout)
        finished_at = str(csc.get("finished_at") or "").strip()
        if not finished_at:
            raise RuntimeError("CSC result.json is missing finished_at")

        marker_proc = runner(
            ["ssh", *ssh_opts, target, f"cat {workday_dir}/last_fetched.txt 2>/dev/null || true"],
            capture_output=True,
            text=True,
            check=True,
        )
        last_fetched = marker_proc.stdout.strip()

        if last_fetched == finished_at:
            log(f"Workday unchanged ({finished_at}); skipping download.")
            write_jobs(out / "jobs.jsonl.gz", [])
            result: dict[str, Any] = {
                "name": "workday-csc",
                "kind": "workday",
                "jobs": 0,
                "seconds": round(time.monotonic() - started),
                "budget_seconds": None,
                "stats": {"workday_skipped_unchanged": 1},
                "failures": [],
            }
            write_json(out / "result.json", result)
            return result

        runner(
            ["scp", *ssh_opts, f"{target}:{workday_dir}/jobs.jsonl.gz", str(out / "jobs.jsonl.gz")],
            check=True,
        )
        runner(
            [
                "ssh",
                *ssh_opts,
                target,
                f"printf '%s\\n' '{finished_at}' > {workday_dir}/last_fetched.txt",
            ],
            check=True,
        )
        failures = [f"ATS board failed: {item}" for item in csc.get("failed_boards", [])]
        result = {
            "name": "workday-csc",
            "kind": "workday",
            "jobs": int(csc.get("jobs_collected", 0)),
            "seconds": round(time.monotonic() - started),
            "budget_seconds": None,
            "stats": {
                "boards_ok": int(csc.get("boards_ok", 0)),
                "boards_missing": int(csc.get("boards_missing", 0)),
                "boards_failed": int(csc.get("boards_failed", 0)),
                "boards_skipped_deadline": int(csc.get("boards_skipped_deadline", 0)),
                "rate_limited": int(csc.get("rate_limit_cooldowns", 0)),
            },
            "failures": failures,
        }
        write_json(out / "result.json", result)
        log(f"Fetched Workday from CSC ({finished_at}): {result['jobs']} jobs.")
        return result


# --------------------------------------------------------------------------- CLI


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m cloud.parallel")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("plan").add_argument("out", type=Path)
    sub.add_parser("discover").add_argument("out", type=Path)
    sub.add_parser("fetch-workday").add_argument("out", type=Path)
    merge_parser = sub.add_parser("merge")
    merge_parser.add_argument("artifacts", type=Path)
    merge_parser.add_argument("out", type=Path)
    gap_parser = sub.add_parser("gap-fill")
    gap_parser.add_argument("merged", type=Path)
    gap_parser.add_argument("out", type=Path)
    collect_parser = sub.add_parser("collect")
    collect_parser.add_argument(
        "kind", choices=["indeed", "linkedin", "linkedin-details", "boards"]
    )
    collect_parser.add_argument("shard", nargs="?", default="")
    collect_parser.add_argument("--plan", type=Path, required=True)
    collect_parser.add_argument("--discover", type=Path)
    collect_parser.add_argument("--inputs", type=Path, help="LinkedIn shard artifacts")
    # A positional output after flags makes argparse consume SHARD as OUT and
    # reject the real output directory. Keep the output explicit for every kind.
    collect_parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "plan":
        plan(args.out)
    elif args.command == "discover":
        discover(args.out)
    elif args.command == "fetch-workday":
        fetch_workday_from_csc(args.out)
    elif args.command == "merge":
        merge(args.artifacts, args.out)
    elif args.command == "gap-fill":
        gap_fill(args.merged, args.out)
    else:
        collect(
            args.kind,
            args.shard,
            plan_dir=args.plan,
            discover_dir=args.discover,
            out=args.out,
            inputs=args.inputs,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
