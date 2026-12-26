"""Create and check a portable Windows demonstration from reviewed local inputs."""

import argparse
import json
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

if __package__:
    from . import release
else:
    import release

ROOT = release.ROOT
PYTHON = ".offline/python/cpython-3.14.11-windows-x86_64-none"
INDEX = "demo-kit.json"
REQUIRED = {
    "Start Demo.cmd",
    "Stop Demo.cmd",
    "frontend/dist/aimi/browser/index.html",
    "frontend/dist/aimi/3rdpartylicenses.txt",
    "backend/requirements.lock",
    "scripts/bootstrap.py",
    PYTHON + "/python.exe",
}
PRIVATE = {".env", "demo-accounts.txt", "aimi.db", "credentials.json", ".npmrc"}
SUFFIXES = {".log", ".db", ".sqlite", ".sqlite3", ".key", ".joblib", ".pfx", ".pyc"}


def local_file(root, name):
    """Accept only canonical relative paths, with no junction or symlink escapes."""
    file = root / name
    if (
        not name
        or "\\" in name
        or ":" in name
        or ".." in Path(name).parts
        or Path(name).is_absolute()
        or Path(name).as_posix() != name
        or not file.is_file()
        or file.resolve() != file.absolute()
        or file.name.lower() in PRIVATE
        or file.suffix.lower() in SUFFIXES
        or any(
            p.lower() in ("runtime", "archive", "node_modules", ".git") for p in Path(name).parts
        )
    ):
        raise ValueError("Unsafe or missing kit input: " + name)
    return file


def inventory(root):
    files = release.inputs(root).copy()
    lock = (root / "backend/requirements.lock").read_text("utf8")
    # Enumerate only the source, reviewed evidence and staged runtime. No model
    # pickles, local installations, npm caches, service logs or demo databases.
    for pattern in (
        "frontend/dist/aimi/3rdpartylicenses.txt",
        ".github/**/*.md",
        ".github/**/*.yml",
        "docs/*.json",
        "docs/evidence/*.json",
        "docs/evidence/*.jsonl",
        "docs/release.md",
        "PROJECT_PROGRESS.txt",
        "backend/requirements.in",
        ".gitignore",
        ".gitattributes",
        PYTHON + "/**/*",
        ".offline/wheels/*.whl",
    ):
        for path in root.glob(pattern):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
                name = path.relative_to(root).as_posix()
                checksum = release.digest(local_file(root, name))
                if name.startswith(".offline/wheels/") and "sha256:" + checksum not in lock:
                    # Staging may also contain wheels from a different lock.
                    continue
                files[name] = checksum
    if missing := REQUIRED - files.keys():
        raise ValueError(f"Missing distribution inputs: {sorted(missing)}")
    wheels = [k for k in files if k.startswith(".offline/wheels/")]
    required = re.findall(r"^[\w.-]+==[^\s]+", lock, re.MULTILINE)
    if not required or len(wheels) != len(required):
        raise ValueError("Stage one approved Windows wheel per locked dependency")
    return dict(sorted(files.items()))


def verify(root):
    index = json.loads((root / INDEX).read_bytes())
    files = index["files"]
    if not REQUIRED <= files.keys() or not any(k.startswith(".offline/wheels/") for k in files):
        raise ValueError("Incomplete kit manifest")
    for name, digest in files.items():
        if release.digest(local_file(root, name)) != digest:
            raise ValueError("Changed kit input: " + name)
    if release.build_id(release.inputs(root)) != index["build"]:
        raise ValueError("The installed application differs from the frozen build")
    return index["build"]


def create(root, output, expected):
    build = release.build_id(release.inputs(root))
    if build != expected:
        raise ValueError("Use the exact tested build")
    files = inventory(root)
    manifest = {"version": "3.2.0", "build": build, "files": files}
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "x", compression=ZIP_DEFLATED, compresslevel=5) as archive:
        for name, checksum in files.items():
            file = local_file(root, name)
            archive.write(file, "AIMI/" + name)
            if release.digest(file) != checksum:
                raise ValueError("File changed during packaging: " + name)
        archive.writestr("AIMI/" + INDEX, json.dumps(manifest, indent=2) + "\n")
    return release.digest(output)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--verify", action="store_true")
    mode.add_argument("--output", type=Path)
    cli.add_argument("--build", help="Expected frozen build for packaging")
    args = cli.parse_args()
    print(verify(ROOT) if args.verify else create(ROOT, args.output, args.build))
