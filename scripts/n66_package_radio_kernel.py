#!/usr/bin/env python3
"""Graft the verified N66 Mav13 drivers and repackage the captured A9 kernel."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

from n66_vendor import verify as verify_vendor


BASELINE_SHA256 = "a3c9874d1e8f023f1de54b8a84c22eec29dc6dee09aa8670cb65ae61f4b4f9d2"
GRAFT_SHA256 = "05bba045d95ed9019cb5b0952c92bf54d60b5e55141de55be505d4531e5ce2cd"
ENGINE_COMMIT = "e7445866a07d06470c9c1cc85aa1c8f2401da493"
TARGET = "n66ap-20H392"


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def package(engine: Path, python: Path, output: Path, plan: bool = False) -> dict:
    engine = engine.resolve()
    if (engine / "n66-vendor.json").is_file():
        verify_vendor(engine)
    else:
        head = subprocess.check_output(["git", "-C", str(engine), "rev-parse", "HEAD"], text=True).strip()
        if head != ENGINE_COMMIT:
            raise ValueError(f"Existing build engine commit changed: {head}")
    sys.path.insert(0, str(engine / "src"))
    from plusra1n.core import PortError, Project  # type: ignore[import-not-found]
    from plusra1n.firmware import resource  # type: ignore[import-not-found]
    from plusra1n.img4 import split_image  # type: ignore[import-not-found]
    from plusra1n.kernel_image import package_lzss  # type: ignore[import-not-found]

    project = Project(engine, TARGET)
    try:
        project.stage("capture")
        baseline = project.stage("kernel")
    except PortError as error:
        raise ValueError(str(error)) from error
    if baseline.get("raw_sha256") == GRAFT_SHA256:
        raw = Path(baseline["raw"])
        if digest(raw) != GRAFT_SHA256 or not baseline.get("image"):
            raise ValueError("Previously staged radio kernel changed")
        print(f"[+] Verified existing N66 radio kernel: {raw}")
        return baseline
    if baseline.get("raw_sha256") != BASELINE_SHA256:
        raise ValueError("Plusra1n N66 baseline kernel is not the verified 20H392 build")
    source_raw = Path(baseline["raw"])
    if not source_raw.is_file() or digest(source_raw) != BASELINE_SHA256:
        raise ValueError("Baseline kernel file changed")
    if plan:
        print(f"Verified Plusra1n baseline and captured ticket for {TARGET}.")
        print(f"Plan: graft Mav13 into {source_raw}, then repackage with the captured ticket.")
        return baseline
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() and digest(output) != GRAFT_SHA256:
        if output.is_symlink() or not output.is_file():
            raise ValueError("Kernel output must be a regular file")
        previous = output.with_name(output.name + f".unverified-{time.time_ns()}")
        output.rename(previous)
        print(f"[+] Preserved the previous unverified graft at {previous}")
    if not output.exists():
        subprocess.run([str(python), str(Path(__file__).with_name("relink_baseband_mav13.py")),
                        "--kc-dst", str(source_raw), "--out", str(output)], check=True)
    if digest(output) != GRAFT_SHA256:
        raise ValueError("Mav13 graft differs from the tested N66AP kernel")

    try:
        source = resource(project, "ipad_target", "KernelCache").read_bytes()
        record = package_lzss(project, output.resolve(), output.read_bytes(), GRAFT_SHA256,
                              source, research=True)
    except PortError as error:
        raise ValueError(str(error)) from error
    image = Path(record["image"])
    ticket = Path(project.stage("capture")["ticket"]).read_bytes()
    payload, wrapped_ticket = split_image(image.read_bytes())
    if wrapped_ticket != ticket or not payload or record["raw_sha256"] != GRAFT_SHA256:
        raise ValueError("The repackaged kernel is not bound to this phone's captured ticket")
    print(f"[+] Packaged captured-device N66 Mav13 kernel: {image}")
    return record


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--engine", type=Path, required=True)
    ap.add_argument("--python", type=Path, required=True, help="Python with pyimg4==0.8.9")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--plan", action="store_true")
    args = ap.parse_args()
    if not args.python.is_file():
        raise ValueError("Python environment is missing")
    result = package(args.engine, args.python, args.out, args.plan)
    print(json.dumps({"raw_sha256": result["raw_sha256"], "image": result["image"]}))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        raise SystemExit(1)
