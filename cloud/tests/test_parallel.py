"""Parallel campaign: shard matrices, artifact round-trips and the publish merge."""

from __future__ import annotations

import json
from pathlib import Path

from cloud import parallel
from cloud.sources.job_boards.simplify import SimplifyListing
from wecanfindintern.domain.location import Location
from wecanfindintern.domain.normalized_job import NormalizedJob


def job(fingerprint: str, source: str = "indeed", description: str | None = None) -> NormalizedJob:
    return NormalizedJob(
        source_fingerprint=fingerprint,
        source=source,
        source_url=f"https://example.com/{fingerprint}",
        title="Software Engineer Intern",
        description=description,
        raw={},
    )


def definition(term: str, country: str, sites=("indeed", "linkedin")) -> dict:
    return {
        "name": f"{country}-{term}",
        "enabled": True,
        "country_code": country,
        "sites": list(sites),
        "query": {"search_term": term, "location": country},
    }


def test_linkedin_matrix_has_one_shard_per_search_term_and_country():
    definitions = [
        definition("software engineer intern", "US"),
        definition("software engineer intern", "CA"),
        definition("MLOps intern", "US"),
        definition("data analyst intern", "US", sites=("indeed",)),
    ]
    swe = "software engineer intern"
    assert parallel.linkedin_shards(definitions) == [
        {"shard": "ca-software-engineer-intern", "term": swe, "country": "CA"},
        {"shard": "us-mlops-intern", "term": "MLOps intern", "country": "US"},
        {"shard": "us-software-engineer-intern", "term": swe, "country": "US"},
    ]
    selected = parallel._definitions_for(definitions, "linkedin", "us-software-engineer-intern")
    assert [d["name"] for d in selected] == ["US-software engineer intern"]
    assert all(d["sites"] == ["linkedin"] for d in selected)
    assert len(parallel._definitions_for(definitions, "indeed", None)) == 4


def test_fetch_workday_from_csc_skips_when_unchanged_and_downloads_when_new(
    tmp_path: Path, monkeypatch
):
    from types import SimpleNamespace

    monkeypatch.setenv("CSC_SSH_HOST", "hfcs.example")
    monkeypatch.setenv("CSC_SSH_USER", "alice")
    monkeypatch.setenv("CSC_SSH_KEY", "fake-key")
    monkeypatch.setenv("CSC_KNOWN_HOSTS", "hfcs.example ssh-ed25519 AAAA")

    csc_result = json.dumps(
        {
            "finished_at": "2026-12-01T03:06:24+00:00",
            "jobs_collected": 42,
            "boards_ok": 100,
            "boards_missing": 2,
            "boards_failed": 1,
            "boards_skipped_deadline": 0,
            "rate_limit_cooldowns": 0,
            "failed_boards": ["workday:bad.wd1.myworkdayjobs.com/bad/Site (HTTP 403)"],
        }
    )

    marker = {"value": "2026-12-01T03:06:24+00:00"}
    scp_called = {"count": 0}

    def fake_runner(cmd, **_kwargs):
        if cmd[0] == "scp":
            scp_called["count"] += 1
            parallel.write_jobs(Path(cmd[-1]), [job("wd-1", "workday")])
            return SimpleNamespace(stdout="")
        remote_cmd = cmd[-1]
        if "result.json" in remote_cmd:
            return SimpleNamespace(stdout=csc_result)
        if "last_fetched.txt" in remote_cmd and remote_cmd.startswith("cat"):
            return SimpleNamespace(stdout=marker["value"] + "\n")
        if "last_fetched.txt" in remote_cmd and remote_cmd.startswith("printf"):
            marker["value"] = "2026-12-01T03:06:24+00:00"
            return SimpleNamespace(stdout="")
        raise AssertionError(f"unexpected command: {cmd}")

    out_skip = tmp_path / "skip"
    res_skip = parallel.fetch_workday_from_csc(out_skip, runner=fake_runner)
    assert res_skip["name"] == "workday-csc"
    assert res_skip["jobs"] == 0
    assert res_skip["stats"] == {"workday_skipped_unchanged": 1}
    assert scp_called["count"] == 0

    marker["value"] = "2026-11-30T15:00:00+00:00"
    out_new = tmp_path / "new"
    res_new = parallel.fetch_workday_from_csc(out_new, runner=fake_runner)
    assert res_new["name"] == "workday-csc"
    assert res_new["jobs"] == 42
    assert res_new["stats"]["boards_ok"] == 100
    assert len(res_new["failures"]) == 1
    assert scp_called["count"] == 1
    assert marker["value"] == "2026-12-01T03:06:24+00:00"
    assert [j.source_fingerprint for j in parallel.read_jobs(out_new / "jobs.jsonl.gz")] == ["wd-1"]


def test_jobs_and_listings_round_trip(tmp_path: Path):
    path = tmp_path / "jobs.jsonl.gz"
    parallel.write_jobs(path, [job("a"), job("b", "linkedin")])
    assert [j.source_fingerprint for j in parallel.read_jobs(path)] == ["a", "b"]
    assert parallel.read_jobs(tmp_path / "missing.jsonl.gz") == []
    listing = SimplifyListing(
        "internships",
        "1",
        "Acme",
        "SWE Intern",
        "https://x",
        Location(city="New York City", region_code="NY", country_code="US"),
        "internship",
        1793000000,
        "Software",
    )
    restored = parallel._listing_from_dict(
        json.loads(json.dumps(parallel._listing_to_dict(listing)))
    )
    assert restored == listing


def _shard(root: Path, name: str, kind: str, jobs: list[NormalizedJob], stats=None, failures=()):
    out = root / f"out-{name}"
    parallel.write_jobs(out / "jobs.jsonl.gz", jobs)
    parallel.write_json(
        out / "result.json",
        {
            "name": name,
            "kind": kind,
            "jobs": len(jobs),
            "seconds": 5,
            "stats": stats or {},
            "failures": list(failures),
        },
    )


def test_gather_artifacts_merges_shards_and_flags_missing_ones(tmp_path: Path):
    parallel.write_json(
        tmp_path / "plan" / "plan.json",
        {
            "sweep_number": 3,
            "sweep_mode": "full",
            "hours_old": None,
            "plan_count": 4,
            "linkedin": [{"shard": "swe", "term": "swe"}, {"shard": "ml", "term": "ml"}],
        },
    )
    parallel.write_json(
        tmp_path / "discover" / "discover.json",
        {
            "stats": {"stapply_jobs_kept": 1},
            "seconds": 60,
            "workday": [
                {"shard": "wd1", "pods": ["workday:wd1.myworkdayjobs.com"], "part": [0, 1]}
            ],
        },
    )
    parallel.write_jobs(tmp_path / "discover" / "stapply.jsonl.gz", [job("s", "oracle")])
    parallel.write_json(tmp_path / "discover" / "simplify.json", [])
    _shard(
        tmp_path,
        "indeed",
        "indeed",
        [job("dup"), job("i")],
        stats={"succeeded": 2, "indeed_succeeded": 2},
    )
    _shard(
        tmp_path,
        "linkedin-swe",
        "linkedin",
        [job("dup", description="longer JD text")],
        stats={"succeeded": 1, "failed": 1},
        failures=["us-swe:linkedin:429"],
    )
    _shard(tmp_path, "boards", "boards", [job("g", "greenhouse")], stats={"ats_boards_ok": 9})

    collected = parallel.gather_artifacts(tmp_path)
    by_id = {j.source_fingerprint: j for j in collected.jobs}
    assert set(by_id) == {"dup", "i", "s", "g"}
    assert by_id["dup"].description == "longer JD text"  # best record wins
    assert collected.query_stats["succeeded"] == 3 and collected.query_stats["failed"] == 1
    assert collected.query_stats["stapply_jobs_kept"] == 1
    missing = sorted(name for name, s in collected.shards.items() if s.get("missing"))
    assert missing == ["linkedin-details", "linkedin-ml", "workday-wd1"]
    assert any("linkedin-ml" in f for f in collected.failures)
    assert "us-swe:linkedin:429" in collected.failures


def test_gather_artifacts_without_discover_still_publishes(tmp_path: Path):
    parallel.write_json(
        tmp_path / "plan" / "plan.json",
        {
            "sweep_number": 1,
            "sweep_mode": "full",
            "hours_old": None,
            "linkedin": [],
        },
    )
    _shard(tmp_path, "indeed", "indeed", [job("i")])
    collected = parallel.gather_artifacts(tmp_path)
    assert [j.source_fingerprint for j in collected.jobs] == ["i"]
    assert any(f.startswith("discover:") for f in collected.failures)


def test_set_output_writes_github_output(tmp_path: Path, monkeypatch):
    target = tmp_path / "out.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(target))
    parallel.set_output("workday", [{"shard": "wd1"}])
    assert target.read_text() == 'workday=[{"shard":"wd1"}]\n'


def test_only_missing_shards_are_hard_failures(tmp_path: Path):
    parallel.write_json(
        tmp_path / "plan" / "plan.json",
        {
            "sweep_number": 1,
            "sweep_mode": "full",
            "hours_old": None,
            "linkedin": [{"shard": "swe", "term": "swe"}, {"shard": "ml", "term": "ml"}],
        },
    )
    _shard(tmp_path, "indeed", "indeed", [job("i")])
    _shard(
        tmp_path,
        "linkedin-swe",
        "linkedin",
        [job("l", "linkedin")],
        failures=["us-swe:linkedin:unfinished: still rate limited at the shard deadline"],
    )
    collected = parallel.gather_artifacts(tmp_path)
    assert sorted(collected.hard_failures) == [
        "discover: artifact missing (SimplifyJobs/Stapply/boards skipped)",
        "linkedin-ml: shard produced no artifact (failed, cancelled or timed out)",
    ]
    # The unfinished LinkedIn query and the missing linkedin-details retry stay soft.
    assert len(collected.failures) == 4


def test_signal_outcome_is_red_only_for_hard_failures(capsys):
    from types import SimpleNamespace

    import pytest

    from cloud.run import signal_outcome

    soft = SimpleNamespace(failures=("us-swe:linkedin:429",), hard_failures=())
    signal_outcome(soft)  # green: annotation only
    assert "::warning title=Collection::1 soft failures" in capsys.readouterr().out

    hard = SimpleNamespace(
        failures=("workday-wd1: shard produced no artifact", "us-swe:linkedin:429"),
        hard_failures=("workday-wd1: shard produced no artifact",),
    )
    with pytest.raises(RuntimeError, match="1 hard failures"):
        signal_outcome(hard)
    signal_outcome(SimpleNamespace(failures=(), hard_failures=()))


def test_linkedin_shard_discards_ids_seen_in_the_window(tmp_path: Path, monkeypatch):
    parallel.write_json(
        tmp_path / "plan" / "plan.json",
        {
            "sweep_number": 2,
            "sweep_mode": "recent-48h",
            "hours_old": 48,
            "linkedin": [
                {
                    "shard": "us-software-engineer-intern",
                    "term": "software engineer intern",
                    "country": "US",
                }
            ],
            "seen_linkedin": ["seen-1"],
        },
    )

    async def fake_queries(selected, **kwargs):
        return [job("seen-1", "linkedin"), job("new-1", "linkedin")], [], {"succeeded": 2}

    fetched = []

    async def fake_hydrate(jobs, cache, **kwargs):
        fetched.extend(j.source_fingerprint for j in jobs)
        return [j.model_copy(update={"description": "JD"}) for j in jobs], {
            "linkedin_detail_fetched": len(jobs)
        }

    monkeypatch.setattr(parallel, "collect_queries", fake_queries)
    monkeypatch.setattr(parallel, "hydrate_linkedin_descriptions", fake_hydrate)
    result = parallel.collect(
        "linkedin",
        "us-software-engineer-intern",
        plan_dir=tmp_path / "plan",
        discover_dir=None,
        out=tmp_path / "out",
    )
    assert fetched == ["new-1"]  # the seen ID never reaches the detail fetch
    assert result["stats"]["linkedin_discarded_seen"] == 1
    assert [
        j.source_fingerprint for j in parallel.read_jobs(tmp_path / "out" / "jobs.jsonl.gz")
    ] == ["new-1"]


def test_linkedin_details_retries_only_jobs_without_a_description(tmp_path: Path, monkeypatch):
    parallel.write_json(tmp_path / "plan" / "plan.json", {"sweep_number": 1, "hours_old": None})
    _shard(
        tmp_path / "inputs",
        "linkedin-a",
        "linkedin",
        [job("a", "linkedin"), job("b", "linkedin", description="has JD"), job("i")],
    )
    _shard(tmp_path / "inputs", "linkedin-b", "linkedin", [job("a", "linkedin")])

    async def fake_hydrate(jobs, cache, **kwargs):
        assert [j.source_fingerprint for j in jobs] == ["a"]  # deduped, JD-less LinkedIn only
        assert kwargs["deadline"] is not None
        return [j.model_copy(update={"description": "retried JD"}) for j in jobs], {
            "linkedin_detail_fetched": 1,
            "linkedin_detail_unfinished": 0,
        }

    monkeypatch.setattr(parallel, "hydrate_linkedin_descriptions", fake_hydrate)
    result = parallel.collect(
        "linkedin-details",
        "",
        plan_dir=tmp_path / "plan",
        discover_dir=None,
        out=tmp_path / "out",
        inputs=tmp_path / "inputs",
    )
    assert result["name"] == "linkedin-details"
    assert result["stats"]["linkedin_retry_pending"] == 1
    assert result["stats"]["linkedin_retry_detail_fetched"] == 1
    out = parallel.read_jobs(tmp_path / "out" / "jobs.jsonl.gz")
    assert [(j.source_fingerprint, j.description) for j in out] == [("a", "retried JD")]

    # publish merge: the retried copy (longer description) replaces the shard copy
    parallel.write_json(
        tmp_path / "inputs" / "plan" / "plan.json",
        {
            "sweep_number": 1,
            "sweep_mode": "full",
            "hours_old": None,
            "linkedin": [{"shard": "a", "term": "a"}, {"shard": "b", "term": "b"}],
        },
    )
    _shard(tmp_path / "inputs", "linkedin-details", "linkedin-details", out)
    merged = {j.source_fingerprint: j for j in parallel.gather_artifacts(tmp_path / "inputs").jobs}
    assert merged["a"].description == "retried JD"


def _collector_artifacts(root: Path) -> None:
    parallel.write_json(
        root / "plan" / "plan.json",
        {
            "sweep_number": 4,
            "sweep_mode": "full",
            "hours_old": None,
            "plan_count": 2,
            "linkedin": [],
        },
    )
    parallel.write_json(root / "discover" / "discover.json", {"stats": {}, "workday": []})
    parallel.write_jobs(root / "discover" / "stapply.jsonl.gz", [job("s", "oracle")])
    listing = SimplifyListing(
        "internships",
        "9",
        "Acme",
        "Software Engineer Intern",
        "https://acme.example/jobs/9",
        Location(city="Austin", region_code="TX", country_code="US"),
        "internship",
        1793000000,
        "Software",
    )
    parallel.write_json(root / "discover" / "simplify.json", [parallel._listing_to_dict(listing)])
    _shard(root, "indeed", "indeed", [job("i")], stats={"succeeded": 1})
    _shard(root, "boards", "boards", [job("g", "greenhouse")])


def test_merge_then_gap_fill_then_publish_inputs(tmp_path: Path, monkeypatch):
    _collector_artifacts(tmp_path / "artifacts")
    summary = parallel.merge(tmp_path / "artifacts", tmp_path / "merged")
    assert summary["plan"]["sweep_number"] == 4 and "merge" in summary["shards"]
    assert len(parallel.read_jobs(tmp_path / "merged" / "merged.jsonl.gz")) == 3

    from cloud import campaign

    def fake_fill(jobs, listings, stats, *, detail_budget_seconds):
        stats["simplify_gap_fill_jobs"] = 1
        return [job("fill", "simplify", description="JD")], {
            "sources": {},
            "coverage": {"recall": 0.5},
        }

    monkeypatch.setattr(campaign, "simplify_gap_fill", fake_fill)
    parallel.gap_fill(tmp_path / "merged", tmp_path / "gapfill")

    inputs = parallel.assemble_publish_inputs(tmp_path)  # finds merged/ and gapfill/
    assert sorted(j.source_fingerprint for j in inputs.jobs) == ["fill", "g", "i", "s"]
    assert inputs.monitor["coverage"]["recall"] == 0.5
    assert inputs.query_stats["simplify_gap_fill_jobs"] == 1
    assert inputs.monitor["shards"]["simplify-gap-fill"]["jobs"] == 1
    assert not inputs.failures and not inputs.hard_failures


def test_publish_inputs_without_gap_fill_is_a_soft_failure(tmp_path: Path):
    _collector_artifacts(tmp_path / "artifacts")
    parallel.merge(tmp_path / "artifacts", tmp_path / "out" / "merged")
    inputs = parallel.assemble_publish_inputs(tmp_path / "out")
    assert sorted(j.source_fingerprint for j in inputs.jobs) == ["g", "i", "s"]
    assert inputs.monitor["coverage"]["reference"] == 1  # measured locally, no network
    assert inputs.monitor["shards"]["simplify-gap-fill"]["missing"] is True
    assert any(f.startswith("simplify-gap-fill:") for f in inputs.failures)
    assert inputs.hard_failures == []


def test_publish_needs_the_merge_artifact(tmp_path: Path):
    import pytest

    with pytest.raises(RuntimeError, match="merge artifact is missing"):
        parallel.assemble_publish_inputs(tmp_path)
