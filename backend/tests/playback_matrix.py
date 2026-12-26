"""Four synthetic journeys, each method twice. Collect prior evidence or run isolated copies."""

import argparse
import json
from pathlib import Path

from aimi.core import db
from aimi.pm.playback_control import JOURNEYS
from playback_trial import trial


def active(template):
    if template is None:
        return set()
    with db.connect(template / "aimi.db") as c:
        return set(
            c.exec_driver_sql("""SELECT json_extract(p.config_json,'$.code')
             FROM pm_model_version v JOIN demo_profile p ON p.id=v.profile_id
             WHERE v.status='active'""").scalars()
        )


def collect(folder, build, *, model_template=None, formula_template=None, run=False):
    """Missing trained evidence is blocked, never counted as a formula pass."""
    records, seen = [], set()
    for expected, template in (("formula", formula_template), ("model", model_template)):
        trained = active(template)
        for fixture, (journey, tag, profile) in JOURNEYS.items():
            output = folder / (expected + "-" + fixture)
            blocked = expected == "model" and profile not in trained and not output.exists()
            failed = None
            if not output.exists() and run and template and not blocked:
                try:
                    trial(template, output, fixture, "standard", fast=True, repeat=True)
                except (AssertionError, TimeoutError) as exc:
                    # A missed predicate must not silently cancel other journeys.
                    failed = type(exc).__name__
            first = None
            for round_no, filename in enumerate(("playback.json", "replay.json"), 1):
                path = output / filename
                case = {
                    "build": build,
                    "case": f"{journey}-{expected}-{round_no}",
                    "fixture": fixture,
                    "parent": tag,
                    "profile": profile,
                    "expected_method": expected,
                    "reviewer": "automated",
                    "independent_review": "pending",
                    "expected": "distinct run, same seed and results, resolved work, scoped PDF",
                    "result": "blocked" if blocked else "not run",
                }
                records.append(case)
                if blocked:
                    case["reason"] = "No active qualified target model in the provided release."
                if not path.is_file():
                    if failed and (round_no == 1 or first):
                        case.update(result="failed", reason=failed)
                    continue
                source = json.loads(path.read_text())
                view = source["view"]
                case.update(
                    evidence=str(path.relative_to(folder)),
                    seed=source["seed"],
                    manifest_digest=source["manifest_digest"],
                    revision=source["profiles"][profile],
                    actual_method=view.get("forecast_method"),
                    first_detector=view["method"],
                    detectors=view.get("detectors", []),
                    samples=view.get("verification_samples"),
                    fallback=view["fallback"],
                    run_id=view["run_id"],
                    script_digest=view["script_digest"],
                    report_id=view["report_id"],
                    first_warning=view["first_warning"],
                    digest=view["result_digest"],
                    during=view["stop_readiness"],
                    after=view["readiness"],
                    outcome=view["outcome"],
                    elapsed=source["wall_seconds"],
                    timed=source["timed"],
                    held_seconds=view["held_ms"] / 1000,
                    start=view["window_start"],
                    end=view["window_end"],
                    observed_minutes=view["actual_minutes"],
                    estimated_minutes=view["estimated_minutes"],
                )
                expected_during, expected_after = {
                    "june": ("8/10", "9/10"),
                    "factory": ("4/5", "5/5"),
                    "air": ("2/3", "3/3"),
                    "marine": ("2/3", "3/3"),
                }[fixture]
                valid = (
                    view["run_id"] not in seen
                    and view["fixture"] == fixture
                    and view["journey"] == journey
                    and view["state"] == "done"
                    and view["outcome"] == "resolved"
                    and case["actual_method"] == expected
                    and expected in case["detectors"]
                    and case["samples"] == 5
                    and view.get("fixture_digest") == source["manifest_digest"]
                    and view.get("profile_revision") == case["revision"]
                    and view["report_id"]
                    and view["first_warning"]
                    and view["result_digest"]
                    and view["stop_readiness"] == expected_during
                    and view["readiness"] == expected_after
                    and view["actual_minutes"] is not None
                    and view["estimated_minutes"] is not None
                )
                seen.add(view["run_id"])
                if round_no == 1:
                    first = case
                else:
                    valid = (
                        valid
                        and first
                        and view["matches_previous"]
                        and all(
                            first[k] == case[k]
                            for k in (
                                "seed",
                                "manifest_digest",
                                "revision",
                                "digest",
                                "script_digest",
                                "first_warning",
                                "first_detector",
                                "detectors",
                                "start",
                                "end",
                            )
                        )
                    )
                case["result"] = "passed" if valid else "failed"
                if not valid:
                    case["reason"] = (
                        view["message"]
                        if view["state"] != "done"
                        else ("Method, timing of actions, verification, scope or replay mismatch.")
                    )
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "matrix.json").write_text(json.dumps(records, indent=2), encoding="utf8")
    return records


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("folder", type=Path)
    cli.add_argument("build")
    cli.add_argument("--formula-template", type=Path)
    cli.add_argument("--model-template", type=Path)
    cli.add_argument("--run", action="store_true")
    records = collect(**vars(cli.parse_args()))
    for case in records:
        print(case["case"], case["result"])
    if any(r["result"] != "passed" for r in records):
        raise SystemExit(1)
