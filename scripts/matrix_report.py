"""Reconcile immutable P9 reports and export synthetic evidence for independent review."""

import argparse
import json
from collections import Counter
from pathlib import Path

from aimi.pm.catalogue import REFERENCE_DIGEST, digest, reference

if __package__:
    from .verify_matrix import cases, visibility
else:
    from verify_matrix import cases, visibility


def audit(rows):
    """Reject omissions, duplicates, mixed inputs and unsubstantiated trained passes."""
    profiles = {p["code"]: p for p in reference()["profiles"]}
    expected = {r["case"]: r for r in cases()}
    for item in cases():
        if item["category"] == "functional":
            expected["model-" + item["case"]] = {k: v for k, v in item.items() if k != "case"}
    for code in profiles:
        for category in ("qualification", "replay"):
            expected[f"{category}-{code}"] = {"profile": code, "category": category}
    indexed = {r["case"]: r for r in rows}
    if (
        set(indexed) != set(expected)
        or len(rows) != len(expected)
        or len({r["run"] for r in rows}) != len(rows)
    ):
        raise ValueError("incomplete matrix or duplicate run")
    pairs = {}
    fixture_pins = {}
    profile_pins = {}
    releases = set()
    totals = {}
    for key, plan in expected.items():
        row = indexed[key]
        code = row["profile"]
        if (
            any(row[k] != v for k, v in plan.items())
            or row["revision"] != profiles[code]["revision"]
        ):
            raise ValueError("case metadata mismatch: " + key)
        pop = reference()["fixtures"][row["fixture"]]["parent_profiles"]
        if code not in pop.get(row["parent"], []):
            raise ValueError("profile not installed on this parent: " + key)
        pin = (row["fixture_digest"], row["seed"])
        if (
            fixture_pins.setdefault(row["fixture"], pin) != pin
            or profile_pins.setdefault(code, row["profile_digest"]) != row["profile_digest"]
        ):
            raise ValueError("fixture or profile changed: " + key)
        if row["result"] not in ("failed", "passed", "blocked", "not run") or not row["build"]:
            raise ValueError("result metadata missing: " + key)
        model = key.startswith(("model-", "qualification-", "replay-"))
        if row["method"] != ("model" if model else "formula"):
            raise ValueError("wrong method for " + key)
        if model:
            releases.add((row["candidate"], row["training_seed"]))
            if row["result"] == "passed":
                if indexed[f"qualification-{code}"]["result"] != "passed":
                    raise ValueError("unqualified result: " + key)
                if row["category"] == "replay" and not any(
                    s["selected"] and s["confirmed"] for s in row["observations"]
                ):
                    raise ValueError("unproven trained replay: " + key)
                if (
                    row["category"] == "functional"
                    and row["kind"] != "missing"
                    and not row["scores"]
                ):
                    raise ValueError("no model score: " + key)
        if "first_warning" in row:
            row.update(visibility(row))
            if row["visible_missed"] and row["result"] == "passed":
                raise ValueError("missed warning reported as a pass: " + key)
        if row["category"] == "duration":
            group = (code, row["days"])
            pair = (row["measurement_digest"], row["decision_digest"], row["parent"], row["build"])
            if pairs.setdefault(group, pair) != pair or not row["speed_parity"]:
                raise ValueError("speed mismatch: " + key)
        bucket = row["method"] + "/" + row["category"]
        totals.setdefault(bucket, Counter())[row["result"]] += 1
    if len(releases) != 1 or len(pairs) != 100:
        raise ValueError("expected one release and 100 duration groups")
    return {
        "catalogue": REFERENCE_DIGEST,
        "count": len(rows),
        "results": totals,
        "speed_groups": len(pairs),
        "fixtures": fixture_pins,
        "missed": sum(bool(r.get("visible_missed")) for r in rows),
        "pending_review": sum(not r.get("reviewer") for r in rows),
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("reports", type=Path, nargs="+")
    cli.add_argument(
        "--compact",
        action="store_true",
        help="Retain transition counts and digests instead of the full sequences.",
    )
    args = cli.parse_args()
    rows = []
    for path in args.reports:
        with path.open(encoding="utf8") as stream:
            rows.extend(json.loads(line) for line in stream)
    summary = audit(rows)
    print(json.dumps(summary, indent=2))
    with args.output.open("x", encoding="utf8") as stream:
        for row in sorted(rows, key=lambda r: r["case"]):
            if args.compact and "transitions" in row:
                transitions = row.pop("transitions")
                row.update(transition_count=len(transitions), transition_digest=digest(transitions))
            print(
                json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False), file=stream
            )
    if any(r["result"] == "failed" for r in rows):
        raise SystemExit(1)
    if summary["pending_review"] or any(r["result"] != "passed" for r in rows):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
