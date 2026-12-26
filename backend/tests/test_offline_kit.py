"""Validate the isolated demo ZIP without requiring a workstation's private caches."""

import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from scripts import package_demo as kit
from scripts import release


def staged(root, monkeypatch):
    wheel = root / ".offline/wheels/approved.whl"
    for name in (*kit.REQUIRED, ".offline/wheels/approved.whl", ".offline/wheels/stale.whl"):
        file = root / name
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_text(name)
    (root / "backend/requirements.lock").write_text(
        "approved==1.0 --hash=sha256:" + release.digest(wheel)
    )
    inputs = {name: release.digest(root / name) for name in kit.REQUIRED}
    monkeypatch.setattr(release, "inputs", lambda root: inputs)
    return release.build_id(inputs)


def test_pack_and_check_without_private_state(tmp_path, monkeypatch):
    build = staged(tmp_path, monkeypatch)
    for private in ("runtime/aimi.db", ".env", "runtime/demo-accounts.txt", "runtime/logs/api.log"):
        p = tmp_path / private
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("private example")
    output = tmp_path / "kit.zip"
    with pytest.raises(ValueError, match="tested build"):
        kit.create(tmp_path, output, "older")
    assert kit.create(tmp_path, output, build) == release.digest(output)
    with pytest.raises(FileExistsError):
        kit.create(tmp_path, output, build)
    with ZipFile(output) as archive:
        assert all(name.startswith("AIMI/") for name in archive.namelist())
        assert not any("runtime/" in n or "stale" in n or ".env" in n for n in archive.namelist())
        archive.extractall(tmp_path / "checked")
    root = tmp_path / "checked/AIMI"
    assert kit.verify(root) == build
    (root / "frontend/dist/aimi/browser/index.html").write_text("changed")
    with pytest.raises(ValueError, match="Changed kit input"):
        kit.verify(root)
    (root / kit.INDEX).write_text(json.dumps({"files": {}}))
    with pytest.raises(ValueError, match="Incomplete"):
        kit.verify(root)
    (tmp_path / ".offline/wheels/approved.whl").write_text("unapproved")
    with pytest.raises(ValueError, match="wheel"):
        kit.inventory(tmp_path)


@pytest.mark.parametrize(
    "name", ["../outside", ".env", "demo-accounts.txt", "runtime/private.json", "app.db", "a:b"]
)
def test_reject_unsafe_package_entries(tmp_path, name):
    if name != "../outside" and ":" not in name:
        path = tmp_path / Path(name)
        path.parent.mkdir(exist_ok=True)
        path.touch()
    with pytest.raises(ValueError):
        kit.local_file(tmp_path, name)
