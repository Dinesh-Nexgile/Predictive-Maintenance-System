import ast
from importlib.util import resolve_name
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "aimi"


def boundaries(path, source):
    domain = path.parts[0]
    for node in ast.walk(ast.parse(source)):
        names = []
        if isinstance(node, ast.Import):
            names = [n.name for n in node.names]
        if isinstance(node, ast.ImportFrom):
            module = resolve_name(
                "." * node.level + (node.module or ""), "aimi." + ".".join(path.parent.parts)
            )
            names = [module + "." + n.name for n in node.names]
        for name in names:
            if domain == "feed" and name.split(".")[0] in ("sqlalchemy", "sqlite3", "alembic"):
                raise ValueError(name)
            if domain == "feed" and name.startswith("aimi.") and not name.startswith("aimi.feed."):
                raise ValueError(name)
            if domain == "core" and name.split(".")[:2] == ["aimi", "pm"]:
                raise ValueError(name)


def test_architecture():
    for path in ROOT.rglob("*.py"):
        boundaries(path.relative_to(ROOT), path.read_text("utf8"))


@pytest.mark.parametrize(
    "domain,source",
    [
        ("core", "from ..pm import x"),
        ("core", "from aimi import pm"),
        ("feed", "from aimi.core.db import connect"),
        ("feed", "import sqlite3 as sql"),
        ("feed", "from sqlalchemy import create_engine"),
    ],
)
def test_reject_banned_imports(domain, source):
    with pytest.raises(ValueError):
        boundaries(Path(domain) / "test.py", source)
