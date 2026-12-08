"""Verify and stage the bundled Plusra1n-derived N66 build engine."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path, PurePosixPath


COMMIT = "e7445866a07d06470c9c1cc85aa1c8f2401da493"


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def verify(root: Path) -> dict:
    data = json.loads((root / "n66-vendor.json").read_text())
    files = data.get("files", {})
    if (data.get("schema"), data.get("commit")) != (1, COMMIT) or len(files) < 350:
        raise ValueError("Bundled N66 build engine manifest changed")
    for name, spec in files.items():
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or spec.get("mode") not in ("100644", "100755"):
            raise ValueError(f"Unsafe build engine source path: {name}")
        source = root / name
        if not source.is_file() or source.is_symlink() or digest(source) != spec["sha256"]:
            raise ValueError(f"Bundled build engine source changed: {name}")
    return data


def copy_to_workspace(source: Path, destination: Path) -> None:
    manifest = verify(source)
    if destination.exists():
        raise FileExistsError(f"Build engine destination already exists: {destination}")
    temporary = destination.with_name(destination.name + ".copying")
    if temporary.exists():
        raise FileExistsError(f"Incomplete engine copy exists: {temporary}")
    try:
        shutil.copytree(source, temporary)
        for name, spec in manifest["files"].items():
            (temporary / name).chmod(0o755 if spec["mode"] == "100755" else 0o644)
        verify(temporary)
        temporary.rename(destination)
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
