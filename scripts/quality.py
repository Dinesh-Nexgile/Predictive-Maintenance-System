"""Traceability, independent review and phase checks. Missing evidence is never a pass."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
MODULES = (
    "pm/assessment",
    "pm/detection",
    "pm/forecasting",
    "pm/calendar",
    "pm/scheduling",
    "pm/readiness",
    "pm/costs",
    "ml/inputs",
    "ml/features",
    "ml/explanations",
    "ml/hybrid",
)
REVIEWERS = (
    "Planner",
    "Planner",
    "Planner",
    "Planner",
    "Planner",
    "Planner",
    "Technician",
    "Leader",
    "Leader and planner",
    "Planner",
    "Planner",
    "Planner",
    "Reviewer",
    "Planner",
    "Security auditor and technician",
)
FEATURE_EXIT = (4, 4, 4, 6, 7, 7, 7, 8, 8, 11, 11, 11, 11, 11, 11)
FIELDS = (
    "build",
    "case",
    "phase",
    "fixture",
    "digest",
    "run",
    "method",
    "reviewer",
    "steps",
    "expected",
    "observed",
    "evidence",
    "correlation_id",
    "status",
)


def rows(text):
    for row in text.splitlines():
        if row.startswith("| "):
            yield [cell.strip() for cell in row.strip("|").split("|")]


def trace():
    source = next((ROOT / "Documentation").glob("IMPLEMENTATION_PLAN*.md")).read_text("utf8")
    records = {}

    def add(code, kind, phase, exercise, reviewer, **more):
        records[code] = dict(
            kind=kind, phase=phase, exercise=exercise, reviewer=reviewer, status="not run", **more
        )

    for i, reviewer in enumerate(REVIEWERS, 1):
        code = f"PM-F{i:02}"
        add(
            code,
            "feature",
            f"P{FEATURE_EXIT[i - 1]}",
            "Complete all listed requirements and examples in the UI.",
            reviewer,
        )
    for row in rows(source.split("### 15.1 Requirements")[-1]):
        code = row[0]
        if re.fullmatch(r"PM-F\d{2}\.\d+", code):
            add(
                code,
                "requirement",
                row[-1],
                row[1],
                records[code.split(".")[0]]["reviewer"],
                implementation=row[2],
            )
        if re.fullmatch(r"DR-\d{2}", code):
            add(code, "demo", row[-1], row[1], "Independent presenter", checks=row[2])
        if re.fullmatch(r"V3-\d{2}", code):
            test, _, what = row[-1].partition(" ")
            if test.startswith("AT-"):
                add(test, "extension", what.split()[0], what, "Independent reviewer", source=code)
    for code, example in re.findall(r"^- `(PM-F\d\d\.A\d+)`:\s*(.+)$", source, re.MULTILINE):
        feature = records[code.split(".")[0]]
        test = "test_" + re.sub(r"\W", "_", code.lower())
        add(
            code,
            "acceptance",
            feature["phase"],
            example,
            feature["reviewer"],
            automated=test,
            manual="not run",
        )
    counts = Counter(x["kind"] for x in records.values())
    if counts != {"feature": 15, "requirement": 46, "acceptance": 26, "demo": 10, "extension": 18}:
        raise ValueError(f"Traceability mismatch {counts}")
    screens = {}
    section = source.split("### 10.3 Screen checklist")[-1].split("### 10.4")[0]
    for row in rows(section):
        if len(row) == 3 and row[0] != "Screen" and not row[0].startswith("-"):
            screens[row[0].strip(chr(96))] = {"exercise": row[1], "reviewer": row[2]}
    phases = {
        r[0]: r[2]
        for r in rows(source.split("### 12.2 Phases and release gates")[-1].split("### 12.3")[0])
        if re.match(r"P\d+ ·", r[0])
    }
    routes = {}
    app = ROOT / "frontend/src/app"
    for module in app.rglob("routes.ts"):
        prefix = module.parent.relative_to(app).parts
        source = module.read_text("utf8")
        paths = re.findall(r"(?:\bpath:\s*|^\s*\[\s*)['\"]([^'\"]+)['\"]", source, re.MULTILINE)
        for path in paths:
            if path not in ("**", "admin", "pm"):
                url = "/" + "/".join((*prefix, path))
                if url in routes:
                    raise ValueError(f"Duplicate screen {url}")
                routes[url] = module.relative_to(app).as_posix()
    return {
        "cases": records,
        "screens": screens,
        "phases": phases,
        "routes": dict(sorted(routes.items())),
    }


def coverage_gaps(report, root=ROOT / "backend/aimi"):
    if report.get("meta", {}).get("branch_coverage") is not True:
        return ["Branch collection must be enabled"]
    errors = []
    files = {name.replace("\\", "/"): entry for name, entry in report["files"].items()}
    for module in MODULES:
        path = root / module
        sources = (
            [path.with_suffix(".py")]
            if path.with_suffix(".py").is_file()
            else list(path.rglob("*.py"))
        )
        if not sources:
            continue
        total = hit = 0
        for source in sources:
            name = "backend/aimi/" + source.relative_to(root).as_posix()
            entry = files.get(name) or files.get(source.resolve().as_posix())
            if not entry:
                errors.append(f"Missing coverage for {name}")
                continue
            summary = entry["summary"]
            branches, covered = summary["num_branches"], summary["covered_branches"]
            if (
                type(branches) is not int
                or type(covered) is not int
                or not 0 <= covered <= branches
            ):
                errors.append(f"Invalid branch counts for {name}")
                continue
            total += branches
            hit += covered
        if hit * 10 < 9 * total:
            errors.append(f"{module} covered {hit}/{total} branches")
    return errors


def test_results(xml):
    results = {}
    for t in ElementTree.parse(xml).iter("testcase"):
        name = t.attrib["name"]
        # Group pytest parameter variants, preserving Playwright's leading [project].
        if name.startswith("test_"):
            name = name.partition("[")[0]
        outcome = (
            "failed"
            if any(t.find(k) is not None for k in ("error", "failure"))
            else ("blocked" if t.find("skipped") is not None else "passed")
        )
        if results.get(name, "passed") == "passed" or outcome == "failed":
            results[name] = outcome
    return results


def suite_gaps(xml):
    results = test_results(xml)
    if not results:
        return [f"{xml.name} has no results"]
    return [
        f"{xml.name} {name} {outcome}" for name, outcome in results.items() if outcome != "passed"
    ]


def _filled(value):
    return bool(value.strip()) if isinstance(value, str) else bool(value)


def review_gaps(round_data, expected_ids, automated):
    gaps = []
    final = round_data["phase"] == "P12"
    if not expected_ids or len(expected_ids) != len(set(expected_ids)):
        gaps.append("Required IDs must be present and unique")
    if not automated:
        gaps.append("Missing automated test results")
    for name, outcome in automated.items():
        if outcome != "passed" and (outcome != "blocked" or final):
            gaps.append(f"{name} {outcome}")
    by_case = {item["case"]: item for item in round_data["results"]}
    if len(by_case) != len(round_data["results"]):
        gaps.append(
            "Duplicate evidence ID. Use distinct cases for distinct role and method combinations."
        )
    if final and (
        round_data.get("clean_rerun") is not True or not _filled(round_data.get("sign_off"))
    ):
        gaps.append("Final review requires a clean full rerun and independent sign-off")
    for code, item in by_case.items():
        if (
            code not in expected_ids
            and item.get("status") != "passed"
            and (
                final
                or item.get("status") not in {"blocked", "not run"}
                or not _filled(item.get("blocked_reason"))
                or not _filled(item.get("deferred_until"))
            )
        ):
            gaps.append(f"{code} unresolved result or missing deferral")
    for code in expected_ids:
        record = by_case.get(code, {})
        if record.get("status") != "passed" or not all(_filled(record.get(k)) for k in FIELDS):
            gaps.append(f"{code} missing evidence or not passed")
        if record.get("build") != round_data["build"]:
            gaps.append(f"{code} inconsistent build")
        if record.get("phase") != round_data["phase"]:
            gaps.append(f"{code} inconsistent phase")
        if re.fullmatch(r"PM-F\d{2}\.A\d+", code):
            name = "test_" + re.sub(r"\W", "_", code.lower())
            variants = [
                status
                for test, status in automated.items()
                if test == name or test.startswith(name + "_")
            ]
            if not variants or set(variants) != {"passed"} or record.get("manual") != "passed":
                gaps.append(f"{code} requires manual and automated passes")
    for defect in round_data["findings"]:
        if defect["status"] == "fixed":
            developer = defect.get("developer") or ""
            retester = defect.get("retester") or ""
            if (
                not developer.strip()
                or not retester.strip()
                or retester.strip().casefold() == developer.strip().casefold()
                or automated.get(defect.get("regression")) != "passed"
                or defect.get("retested") is not True
            ):
                gaps.append("Missing independent retest or regression")
        elif defect["severity"] != "Low" or round_data["phase"] == "P12":
            gaps.append(f"Open {defect['severity']} finding")
    return gaps


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--coverage", type=Path)
    parser.add_argument("--round", type=Path)
    parser.add_argument("--junit", type=Path)
    parser.add_argument("--suite", type=Path, nargs="+")
    args = parser.parse_args()
    target = ROOT / "docs/traceability.json"
    register = trace()
    if args.write:
        target.write_text(json.dumps(register, indent=2, ensure_ascii=False) + "\n", "utf8")
    if register != json.loads(target.read_text("utf8")):
        raise SystemExit("Traceability differs from the source plan")
    failures = []
    for suite in args.suite or ():
        failures.extend(suite_gaps(suite))
    if args.coverage:
        failures.extend(coverage_gaps(json.loads(args.coverage.read_text("utf8"))))
    if args.round:
        data = json.loads(args.round.read_text("utf8"))
        if not data["required"] or not args.junit:
            raise SystemExit("Supply the applicable case list and JUnit report")
        if data["phase"] == "P12" and set(register["cases"]) - set(data["required"]):
            raise SystemExit("Full review requires the complete register")
        failures.extend(review_gaps(data, data["required"], test_results(args.junit)))
    if failures:
        raise SystemExit("\n".join(failures))
    print("Passed requested checks.", len(register["cases"]), "registered cases.")
