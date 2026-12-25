"""Compare business values for two independent June rehearsal evidence trees."""

import json
import sys
from pathlib import Path


def facts(folder):
    def events(branch):
        path = folder / branch / "evidence.jsonl"
        return [json.loads(row) for row in path.read_text(encoding="utf8").splitlines()]

    def one(rows, step):
        matches = [r for r in rows if r["step"] == step]
        if len(matches) != 1:
            raise ValueError(f"Expected one {step} in {folder}, found {len(matches)}")
        return matches[0]

    start = events(".")
    opening = one(start, "opening")
    batch = one(start, "first batch")
    warning = one(start, "first warning")
    decision = one(start, "decision point")
    first = warning["recommendation"]["what_changed"]
    basis = decision["recommendation"]["what_changed"]
    result = {
        "fixture": opening["digest"],
        "script": opening["script"],
        "active_models": opening["active_models"],
        "initial": [opening["available"], opening["total"]],
        "first_batch": [batch["slots"], batch["conditions"]],
        "onset": first["change_began_at"],
        "first": [warning[k] for k in ("processed_seq", "first", "visible", "origin", "severity")],
        "readings": [
            [r[k] for k in ("code", "observed_at", "value", "low", "high", "unit")]
            for r in first["signals"]
        ],
        "decision": [
            decision["clock"],
            decision["deadline"],
            basis["forecast_method"],
            basis["remaining_hours"],
        ],
        "trajectory": [
            [
                r[k]
                for k in ("processed_seq", "clock", "deadline", "recommendation", "action", "hours")
            ]
            for r in start
            if r["step"] == "observed"
        ],
    }
    repair = events("replacement")
    for branch, rows in (
        ("replacement", repair),
        ("inspection", events("inspection")),
        ("delayed", events("delayed")),
    ):
        completion = one(rows, "recorded")["completion"]
        details = result[branch] = {
            "completion": [
                completion[k]
                for k in (
                    "action_kind",
                    "finding",
                    "downtime_start_at",
                    "downtime_end_at",
                    "recorded_at",
                )
            ],
            "verification": [
                [r["processed_seq"], r["clock"], r["status"], r["basis"]["healthy_samples"]]
                for r in rows
                if r["step"] == "verification"
            ],
        }
        if branch != "delayed":
            slots = one(rows, "window evaluation")["evaluation"]["candidates"]
            confirmed = one(rows, "confirmed")
            details["windows"] = [
                [r["start_at"], r["end_at"], r["status"], r["margin"], r["conflicts"]]
                for r in slots
            ]
            details["kits"] = sum(
                r["quantity"] for r in confirmed["booking"]["allocations"] if r["kind"] == "part"
            )
            details["availability"] = [
                confirmed["projection"]["available"],
                one(rows, "work in progress")["available"],
            ]
        if branch != "inspection":
            report = one(rows, "comparison")["report"]["result"]
            details["actions"] = one(rows, "closed")["actions"]
            details["costs"] = [
                report["planned"]["observed_min"],
                report["alternative"]["downtime_min"],
                report["difference"]["minutes"],
                report["planned"]["total_minor"],
                report["planned"]["missing"],
            ]
    result["threshold"] = one(events("unattended"), "unattended threshold")["clock"]
    result["reset"] = one(repair, "reset")["digest"]
    return opening["run_id"], result


def compare(a, b):
    first_id, first = facts(a)
    second_id, second = facts(b)
    if first_id == second_id:
        raise ValueError("Use two separate starts with different run IDs.")
    differences = {k: [v, second[k]] for k, v in first.items() if v != second[k]}
    if differences:
        raise ValueError(json.dumps(differences, indent=2))
    return first


if __name__ == "__main__":
    print(json.dumps(compare(Path(sys.argv[1]), Path(sys.argv[2])), indent=2))
