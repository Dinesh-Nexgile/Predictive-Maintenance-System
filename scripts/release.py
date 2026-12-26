"""Freeze a V3.2 candidate, prepare independent review sheets and rule on one evidence set."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree

if __package__:
    from . import benchmark_check, quality
else:
    import benchmark_check
    import quality

ROOT = quality.ROOT
ROLES = ("planner", "leader", "technician", "reviewer", "admin", "auditor", "ingest")
APPROVERS = ("QA", "maintenance", "presenter", "engineering", "product")
SUITES = ("tests.xml", "angular.xml", "browser.xml")
FIXTURES = ("june", "factory", "air", "marine")
EXTRA = (
    "offline installation and upgrades",
    "offline browser and local inference",
    "verified restore and rebuilt projections",
    "verified fallback",
    "synthetic labels",
    "seven-role API matrix",
    "26 report combinations",
    "advanced June",
    "equipment, drivers and five durations",
    "S01–S14",
    "ten-day 1× baseline",
    "feedback and independent retests",
    "untreated controls",
    "DR-05.T1",
    "DR-05.T2",
    "Quick 4× twice",
    "Standard 2× twice",
    "Technical 1× twice",
)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inputs(root=ROOT, models=None):
    """Hash actual working files, including uncommitted additions and compiled assets."""
    files = {}
    for folder in (
        "backend/aimi",
        "backend/migrations",
        "backend/tests",
        "fixtures",
        "scripts",
        "frontend/src",
        "frontend/e2e",
        "frontend/scripts",
        "frontend/public",
        "frontend/dist/aimi/browser",
        "Documentation",
    ):
        for file in (root / folder).rglob("*"):
            if file.is_file() and not {"__pycache__", "node_modules"}.intersection(file.parts):
                files[file.relative_to(root).as_posix()] = digest(file)
    for name in (
        "README.md",
        "pyproject.toml",
        "backend/requirements.lock",
        "backend/openapi.json",
        "docs/traceability.json",
        "docs/acceptance.json",
        "frontend/playwright.config.ts",
    ):
        files[name] = digest(root / name)
    for pattern in ("frontend/*.json", "docs/*.md", "models/**/*.json", "*.cmd"):
        for file in root.glob(pattern):
            if file.name != "release.md":
                files[file.relative_to(root).as_posix()] = digest(file)
    if models:
        # Only publish relative artifact names and hashes. Never traverse the runtime home.
        for file in models.rglob("*"):
            if file.is_file() and file.suffix in {".joblib", ".json", ".npz"}:
                files["candidate/" + file.relative_to(models).as_posix()] = digest(file)
        if not any(k.endswith(".joblib") for k in files if k.startswith("candidate/")):
            raise ValueError("Point --models at the registered bundle directory")
    if "frontend/dist/aimi/browser/index.html" not in files:
        raise ValueError("Build the production client first")
    return dict(sorted(files.items()))


def build_id(files):
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def stamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", "utf8")


def review_sheet(build, method):
    trace = quality.trace()
    checks = {k: (v["exercise"], v["reviewer"]) for k, v in trace["cases"].items()}
    if method == "full":
        criteria = json.loads((ROOT / "docs/acceptance.json").read_bytes())
        checks.update({case: (text, "QA") for case, text in criteria.items()})
    screens = {
        **trace["screens"],
        "Supervised playback": {
            "exercise": "Consent, restore, real actors, checks, timing, summary and replay",
            "reviewer": "Independent presenter",
        },
        "Report export": {
            "exercise": "Cutoff, scope, formats, retry, revoked permissions and download",
            "reviewer": "QA",
        },
    }
    for screen, spec in screens.items():
        for role in ROLES:
            checks[f"Screen/{screen}/{role}"] = (spec["exercise"], spec["reviewer"])
    for route in trace["routes"]:
        checks["Route" + route] = ("Check access, navigation, refresh and §10.3 states", "QA")
    for phase, expected in trace["phases"].items():
        checks[phase] = (expected, "QA")
    checks.update({case: (case, "QA") for case in EXTRA})
    if method == "full":
        checks.update({f"DR-04.T{i}": (f"§5.17 test {i}", "ML lead") for i in range(1, 16)})
        checks["20 active and eligible revisions"] = ("Match all current versions", "ML lead")
    results = []
    for name, (expected, assigned) in checks.items():
        row = dict.fromkeys(quality.FIELDS, "")
        row.update(
            case=name,
            expected=expected,
            assigned=assigned,
            status="not run",
            build=build,
            phase="P12",
            manual="not run",
        )
        results.append(row)
    return {
        "phase": "P12",
        "build": build,
        "method": method,
        "required": list(checks),
        "results": results,
        "findings": [],
        "tests_added": [],
        "exceptions": [],
        "change_requests": [],
        "clean_rerun": False,
        "sign_off": {name: "" for name in APPROVERS},
        "decision_date": "",
        "decision": "hold",
    }


def freeze(folder, method, models):
    if method == "full" and not models:
        raise ValueError("A full candidate needs the exact registered model bundle")
    files = inputs(models=models)
    build = build_id(files)
    folder.mkdir(parents=True, exist_ok=False)
    save(
        folder / "candidate.json",
        {
            "build": build,
            "files": files,
            "method": method,
            "frozen_at": stamp(),
            "version": "3.2.0",
            "base": (
                subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
                if (ROOT / ".git").exists()
                else None
            ),
        },
    )
    save(folder / "review.json", review_sheet(build, method))
    return build


def evidence_file(folder, name):
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Missing evidence file")
    path = (folder / name).resolve()
    if not path.is_relative_to(folder.resolve()) or not path.is_file() or not path.stat().st_size:
        raise ValueError("Missing or external evidence file")
    if path.suffix.lower() not in {".json", ".jsonl", ".xml", ".md", ".pdf", ".csv", ".png"}:
        raise ValueError("Unexpected evidence type")
    return path


def check_reviews(review, build, method, folder, automated):
    template = review_sheet(build, method)
    expected = template["required"]
    exercises = {r["case"]: r["expected"] for r in template["results"]}
    if (review.get("phase"), review.get("build"), review.get("method")) != ("P12", build, method):
        return ["Wrong review phase, method or build"]
    errors = quality.review_gaps(review, expected, automated)
    if review.get("required") != expected:
        errors.append("Incomplete or altered review scope")
    if not review["tests_added"]:
        errors.append("Missing regression inventory")
    if method == "formula" and not any(
        r.get("scope") == "trained" and r.get("status") == "blocked" and r.get("reason")
        for r in review["exceptions"]
    ):
        errors.append("Explicit trained-path exception required")
    if method == "full" and review["exceptions"]:
        errors.append("Unresolved exception in full demonstration")
    signatures = review["sign_off"]
    if not isinstance(signatures, dict) or not all(
        isinstance(signatures.get(k), str) and signatures[k].strip() for k in APPROVERS
    ):
        errors.append("Missing independent approvals")
    elif signatures["presenter"].casefold().strip() in {
        "automated",
        "pending",
        signatures["engineering"].casefold().strip(),
    }:
        errors.append("Independent presenter required")
    if review["decision"] != method or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}", review["decision_date"]
    ):
        errors.append("Missing dated product decision")
    else:
        datetime.fromisoformat(review["decision_date"])
    for record in review["results"]:
        if record["status"] != "passed":
            continue
        if record["case"] in exercises and record["expected"] != exercises[record["case"]]:
            errors.append(record["case"] + " changed expected behavior")
        if record["case"].startswith("Screen/") and record["manual"] != "passed":
            errors.append(record["case"] + " missing manual review")
        if not re.fullmatch("[0-9a-f]{64}", record["digest"]):
            errors.append(record["case"] + " missing fixture checksum")
        try:
            evidence_file(folder, record["evidence"])
        except ValueError:
            errors.append(record["case"] + " needs a local evidence file")
    return errors


def journey_gaps(rows, method, build):
    errors, seen = [], set()
    expected = {
        f"J{n}-{path}-{i}" for n in range(1, 5) for path in ("formula", "model") for i in (1, 2)
    }
    if len(rows) != 16 or {r["case"] for r in rows} != expected:
        errors.append("Keep all sixteen cases including blocked model trials")
    for path in ("formula", "model") if method == "full" else ("formula",):
        for n, fixture in enumerate(FIXTURES, 1):
            name = f"J{n}-{path}"
            trials = [r for r in rows if r.get("case") in (name + "-1", name + "-2")]
            if len(trials) != 2 or len({r["case"] for r in trials}) != 2:
                errors.append(f"{name} needs two runs")
                continue
            for row in trials:
                uid = row.get("run_id")
                if not (
                    row.get("build") == build
                    and row.get("fixture") == fixture
                    and uid
                    and uid not in seen
                    and row.get("result") == "passed"
                    and row.get("actual_method") == path
                    and row.get("report_id")
                    and row.get("digest")
                    and row.get("manifest_digest")
                    and row.get("outcome") == "resolved"
                    and row.get("samples") == 5
                    and row.get("during") == ("8/10", "4/5", "2/3", "2/3")[n - 1]
                    and row.get("after") == ("9/10", "5/5", "3/3", "3/3")[n - 1]
                    and all(row.get(k) for k in ("first_warning", "revision", "script_digest"))
                    and row.get("independent_review") == "passed"
                ):
                    errors.append(row["case"] + " invalid or unreviewed journey")
                seen.add(uid)
            if any(
                trials[0].get(k) != trials[1].get(k)
                for k in ("digest", "manifest_digest", "revision", "script_digest", "first_warning")
            ):
                errors.append(f"{name} changed between runs")
    return errors


def sequence_gaps(candidate, timing, recovery, suites):
    times = [
        candidate["frozen_at"],
        timing["timestamp"],
        timing["updated_at"],
        recovery["started_at"],
        recovery["updated_at"],
        suites["started"],
        suites["finished"],
    ]
    parsed = [datetime.fromisoformat(at) for at in times]
    if any(at.tzinfo is None for at in parsed) or parsed != sorted(parsed):
        return ["Timing, recovery and review were not run serially after freeze"]
    if timing["issue"] != 82 or recovery["issue"] != 83:
        return ["Unexpected evidence producer"]
    if not timing.get("reviewer") or not recovery.get("reviewer"):
        return ["Record the timing and offline recovery witnesses"]
    for check in ("services", "journey", "physical_disconnection"):
        if recovery["checks"][check]["status"] != "passed":
            return ["Unverified recovery check " + check]
    return []


def assess(folder, models=None):
    """A hold is a recorded decision, never an approval of an incomplete round."""
    candidate = json.loads((folder / "candidate.json").read_bytes())
    build, method = candidate["build"], candidate["method"]
    errors, artifacts, counts = [], {}, {}
    if method not in ("full", "formula") or (
        method == "full"
        and not any(
            k.startswith("candidate/") and k.endswith(".joblib") for k in candidate["files"]
        )
    ):
        errors.append("Invalid release type or missing model bundle")
    if build_id(candidate["files"]) != build or build_id(inputs(models=models)) != build:
        errors.append("Frozen sources, bundle or instructions changed")
    automated = {}

    def read(name):
        path = evidence_file(folder, name)
        artifacts[name] = digest(path)
        return path

    def load(name):
        return json.loads(read(name).read_bytes())

    for item in (
        *SUITES,
        "coverage.json",
        "verification.json",
        "benchmark.json",
        "recovery.json",
        "matrix.json",
        "review.json",
    ):
        try:
            if item in SUITES:
                path = read(item)
                errors.extend(quality.suite_gaps(path))
                tests = list(ElementTree.parse(path).iter("testcase"))
                counts[item] = len(tests)
                if item == "tests.xml":
                    automated = quality.test_results(path)
                if item == "browser.xml":
                    for browser in ("chrome", "edge", "firefox"):
                        if not any(f"[{browser}]" in t.attrib["name"] for t in tests):
                            errors.append("Missing browser " + browser)
                continue
            data = load(item)
            if item == "coverage.json":
                errors.extend(quality.coverage_gaps(data))
            elif item == "matrix.json":
                errors.extend(journey_gaps(data, method, build))
            elif item == "review.json":
                errors.extend(check_reviews(data, build, method, folder, automated))
                for row in data["results"]:
                    if row["status"] == "passed":
                        read(row["evidence"])
            else:
                if item == "benchmark.json":
                    benchmark_check.judge(data)
                if data.get("build") != build or data.get("status") != "passed":
                    errors.append(f"{item} failed, blocked or wrong build")
                if item == "verification.json":
                    if data.get("purpose") != "release":
                        errors.append("A development diagnostic cannot approve a release")
                    read("browser-details.json")
                    if (
                        artifacts["browser-details.json"]
                        != data["artifacts"]["browser-details.json"]
                    ):
                        errors.append("Browser detail record changed")
                    errors.extend(
                        sequence_gaps(
                            candidate, load("benchmark.json"), load("recovery.json"), data
                        )
                    )
                    for name in (*SUITES, "coverage.json"):
                        if (
                            not artifacts.get(name)
                            or data["artifacts"].get(name) != artifacts[name]
                        ):
                            errors.append(f"{name} missing or changed after verification")
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            ElementTree.ParseError,
        ) as exc:
            errors.append(f"{item} unavailable or invalid ({type(exc).__name__})")
    result = {
        "date": stamp(),
        "build": build,
        "requested": method,
        "decision": "hold" if errors else method,
        "blockers": errors,
        "artifacts": artifacts,
        "tests": counts,
        "version": candidate["version"],
    }
    save(folder / "decision.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "assess"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--method", choices=("formula", "full"), default="formula")
    parser.add_argument("--models", type=Path)
    args = parser.parse_args()
    if args.action == "freeze":
        print(freeze(args.folder, args.method, args.models))
        return 0
    result = assess(args.folder, args.models)
    print(result["decision"], len(result["blockers"]), "blockers", args.folder / "decision.json")
    return int(result["decision"] == "hold")


if __name__ == "__main__":
    sys.exit(main())
