"""Release measurement gates checked without a clock, browser or production home."""

import pytest

from scripts.benchmark_check import DURATION, HOUR, RAM, judge, ledger_ok, slots, stats, summarize


def test_slots_include_gaps_once_and_clip_at_split():
    end = HOUR + HOUR // 2
    samples = [("pump", 0, HOUR), ("pump", HOUR, end), ("fan", 0, HOUR)]
    gaps = [("fan", HOUR)]
    channels = {"pump", "fan"}
    assert slots(channels, 0, end, samples, gaps)
    assert not slots(channels, 0, end, samples, gaps * 2)
    assert not slots(channels, 0, end, samples + samples[:1], gaps)
    assert not slots(channels, 0, end, samples, [])
    assert not slots(channels, 0, end, samples, [("pump", HOUR)])
    assert not slots(channels, 0, end, [*samples[:-1], ("fan", 0, end)], gaps)


def session(run):
    batches = [
        {
            "seq": seq,
            "start_at": start * HOUR,
            "end_at": end * HOUR,
            "received": 59 * (end - start),
            "missing": end - start,
            "expected": 60 * (end - start),
            "ordered": True,
            "slots_ok": True,
            "visibility_s": {"equipment": 3.1, "readiness": 5.0},
            "completion_s": 3.0,
        }
        for seq, start, end in [(1, 0, 3), (2, 3, 8)]
    ]
    return {
        "start_at": 0,
        "end_at": 8 * HOUR,
        "processed": 2,
        "committed": 2,
        "carry_to": None,
        "db_ok": True,
        "drained": True,
        "batches": batches,
        "run_id": str(run),
        "digest": "fixture-digest",
        "duration_s": DURATION,
        "uninterrupted": True,
        "samples": [{"elapsed_s": i, "queue": i % 2, "rss_bytes": RAM} for i in range(DURATION)],
    }


def test_split_must_preserve_order_and_carry():
    entry = session(1)
    assert ledger_ok(entry)
    entry["batches"][1]["start_at"] += HOUR
    assert not ledger_ok(entry)
    entry["batches"].pop()
    entry.update(processed=1, committed=1, end_at=3 * HOUR)
    assert not ledger_ok(entry)
    entry["carry_to"] = 8 * HOUR
    assert ledger_ok(entry)
    entry["batches"][0]["ordered"] = False
    assert not ledger_ok(entry)


@pytest.fixture
def report():
    sessions = [session(i) for i in range(5)]
    for item in sessions:
        summarize(item)
    return {
        "mode": "full",
        "errors": [],
        "environment": {
            "physical_cores": 4,
            "ram_bytes": 16_000_000_000,
            "free_disk_bytes": 10_000_000_000,
            "browser": "test",
        },
        "sessions": sessions,
        "starts": [{"seconds": 10} for _ in range(5)],
        "resets": [{"seconds": 20} for _ in range(5)],
        "exports": [{"seconds": 10, "rows": 1000, "verified": True} for _ in range(20)],
    }


def test_nearest_rank_and_individual_start_gate(report):
    assert stats([]) == {"count": 0, "p95": None, "max": None}
    assert stats(range(1, 21)) == {"count": 20, "p95": 19, "max": 20}
    report["exports"][0]["seconds"] = 11
    judge(report)
    assert report["status"] == "passed"
    report["starts"][3]["seconds"] = 31
    judge(report)
    assert report["status"] == "failed" and report["gates"]["starts"] == "failed"
    report["exports"][1]["seconds"] = 10.01
    judge(report)
    assert report["gates"]["exports"] == "failed"


def test_missing_memory_or_visibility_blocks_sign_off(report):
    trial = report["sessions"][3]
    trial["samples"][2]["rss_bytes"] = None
    trial["batches"][0]["visibility_s"].pop("equipment")
    summarize(trial)
    judge(report)
    assert report["status"] == "blocked"
    assert report["gates"]["session_4.memory"] == "blocked"
    assert report["gates"]["session_4.visibility_seconds"] == "blocked"


def test_smoke_never_passes_and_weak_hardware_is_explicit(report):
    report["mode"] = "smoke"
    report["environment"]["physical_cores"] = 2
    report["sessions"][0]["uninterrupted"] = False
    judge(report)
    assert report["status"] == "blocked"
    assert report["gates"]["cores"] == "failed"
    assert report["gates"]["session_1.duration"] == "failed"


def test_rechecking_raw_evidence_never_reuses_a_passing_summary(report):
    judge(report)
    assert report["status"] == "passed"
    report["exports"][0]["seconds"] = -1
    trial = report["sessions"][0]
    trial["batches"][0]["visibility_s"]["equipment"] = float("nan")
    trial["batches"][1]["ordered"] = False
    trial["samples"][2]["rss_bytes"] = RAM + 1
    judge(report)
    assert report["status"] == "blocked"
    assert report["gates"]["exports"] == "blocked"
    assert report["gates"]["session_1.visibility_seconds"] == "blocked"
    assert report["gates"]["session_1.memory"] == "failed"
    assert report["gates"]["session_1.ledger"] == "failed"
