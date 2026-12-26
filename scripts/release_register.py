"""Reconcile the GitHub tracker and V3.2 control tables with the offline kit."""

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN = next((ROOT / "Documentation").glob("IMPLEMENTATION_PLAN*.md"))
SOURCE = "https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/"


def limits():
    source = PLAN.read_text("utf8")

    def table(start, end, size):
        subset = source.split("\n" + start, 1)[1].split("\n" + end, 1)[0]
        lines = [s for s in subset.splitlines() if s.startswith("| ")]
        if len(lines) != size + 2:
            raise ValueError(f"Review changed plan section {start}")
        return "\n".join(lines)

    return (
        "# V3.2 demonstration limits and decision owners\n\n"
        "These are demonstration assumptions. Only the named authorities can confirm "
        "the corresponding operational requirements. Use the [operator guide](operator.md) "
        "and retain every unresolved discrepancy. The tables below reproduce sections "
        f"13 and 14 of the [approved plan](../Documentation/{PLAN.name}).\n\n"
        "## 23 decisions and future owners\n\n"
        + table("## 14.", "## 15.", 23)
        + "\n\n## 13 risks and responses\n\n"
        + table("### 13.1", "### 13.2", 13)
        + "\n\n## 12 reduced controls\n\n"
        + table("### 13.2", "## 14.", 12)
        + "\n"
    )


def issue_register(issues):
    """Keep published merge order, including handoffs that aren't declared inputs."""
    by_id = {item["number"]: item for item in issues}
    expected = set(range(1, 88))
    if not expected.issubset(by_id):
        raise ValueError("Incomplete GitHub snapshot")
    guide = next(
        x["body"]
        for x in by_id[87]["comments"]
        if "Implementation waves and merge order" in x["body"]
    )
    result = {}
    for row in guide.splitlines():
        if not re.match(r"^\| #\d+ ", row):
            continue
        title, inputs, handoffs, check = map(str.strip, row.strip("|").split("|", 3))
        number = int(title[1:].split()[0])
        issue = by_id[number]
        (wave,) = [int(x["name"][5:]) for x in issue["labels"] if x["name"].startswith("Wave ")]
        phase = re.match(r"^\[(P\d+)", issue["title"])[1]
        dependencies = [int(n) for n in re.findall(r"#(\d+)", inputs + " " + handoffs)]
        if number in result or set(dependencies) - set(result):
            raise ValueError(f"Review order or dependencies at #{number}")
        text = issue["body"].split("## Acceptance criteria", 1)[1]
        criteria = re.findall(r"^- \[[ xX]\] (.+)$", text, re.MULTILINE)
        if not criteria:
            raise ValueError(f"No criteria at #{number}")
        result[number] = {
            "wave": wave,
            "phase": phase,
            "title": title,
            "state": issue["state"],
            "dependencies": dependencies,
            "check": check,
            "criteria": criteria,
        }
    if set(result) != expected - {87}:
        raise ValueError("Missing merge checks")
    return result


def index(issues):
    lines = [
        "# V3.2 delivery and acceptance index",
        "",
        "GitHub snapshot of [tracker #87](" + SOURCE + "87) and its published handoffs. "
        "The State column records GitHub issue state at collection. "
        "Use the [release record](release.md) for the actual decision. "
        "Each link opens the full issue. The [local checklist](acceptance.json) preserves "
        "the individual criteria in the same order, including repeated evidence controls.",
        "",
    ]
    previous = None
    for number, row in issue_register(issues).items():
        if previous != row["wave"]:
            previous = row["wave"]
            if previous > 1:
                lines.append("")
            lines += [
                f"## Wave {previous}",
                "",
                "| Task | Phase | State | Inputs and handoffs | Criteria | Integration check |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        depends = " ".join(f"#{n}" for n in row["dependencies"]) or "—"
        check = row["check"].replace("|", r"\|")
        lines.append(
            f"| [{row['title']}]({SOURCE}{number}) | {row['phase']} | {row['state']} "
            f"| {depends} | {len(row['criteria'])} | {check} |"
        )
    return "\n".join(lines).rstrip() + "\n"


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("snapshot", type=Path, help="GitHub issue list, including labels and comments")
    args = cli.parse_args()
    data = json.loads(args.snapshot.read_bytes())
    checks = {
        f"#{number}.{n}": criterion
        for number, issue in issue_register(data).items()
        for n, criterion in enumerate(issue["criteria"], 1)
    }
    (ROOT / "docs/acceptance.json").write_text(
        json.dumps(checks, indent=2, ensure_ascii=False) + "\n", encoding="utf8", newline="\n"
    )
    (ROOT / "docs/delivery.md").write_text(index(data), encoding="utf8", newline="\n")
    (ROOT / "docs/demo-limits.md").write_text(limits(), encoding="utf8", newline="\n")
