#!/usr/bin/env python3
"""Build the N66 telephony patch from a fresh Plusra1n Cryptex and stock IPSW."""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
import tarfile
from pathlib import Path

from n66_stage_radio_patch import (DEFAULT_OUT, ORIGINAL_DSC_SHA256,
                                   PATCHED_DSC_SHA256, stage)


ROOT = Path(__file__).resolve().parent.parent
MEMBER = "System/Library/Caches/com.apple.dyld/dyld_shared_cache_arm64.05"


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def extract_member(archive: Path, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tf:
        members = [m for m in tf.getmembers() if m.name.lstrip("./") == MEMBER]
        if len(members) != 1 or not members[0].isfile():
            raise ValueError("Cryptex archive does not contain one regular telephony subcache")
        source = tf.extractfile(members[0])
        if source is None:
            raise ValueError("Could not read the telephony subcache")
        with output.open("wb") as target:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                target.write(block)
    if digest(output) != ORIGINAL_DSC_SHA256:
        raise ValueError("Plusra1n telephony subcache differs from the tested N66 baseline")


def prepare(engine: Path, stock_os_dmg: Path, work: Path, out: Path,
            plan: bool = False) -> None:
    archive = engine / "work/targets/n66ap-20H392/install-media/cryptex-system.tar.gz"
    if not archive.is_file() or not stock_os_dmg.is_file():
        raise ValueError("Prepared Cryptex or verified stock OS image is missing")
    if plan:
        print(f"Plan: extract {MEMBER} from {archive}; patch Mav13 profile; stage N66 masks.")
        return
    work.mkdir(parents=True, exist_ok=True)
    original, patched = work / "dyld_shared_cache_arm64.05.original", work / "dyld_shared_cache_arm64.05.n66"
    if original.exists():
        if digest(original) != ORIGINAL_DSC_SHA256:
            raise ValueError("Existing original telephony subcache changed")
    else:
        extract_member(archive, original)
    binary = work / "dscpatch_n71"
    source = ROOT / "src/dscpatch_n71.c"
    if not binary.exists() or binary.stat().st_mtime < source.stat().st_mtime:
        subprocess.run(["clang", "-O2", "-Wall", "-Wextra", str(source), "-o", str(binary)], check=True)
        subprocess.run(["codesign", "-f", "-s", "-", str(binary)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if patched.exists():
        if digest(patched) != PATCHED_DSC_SHA256:
            raise ValueError("Existing patched telephony subcache changed")
    else:
        subprocess.run([str(binary), str(original), str(patched), "--n66"], check=True)
        if digest(patched) != PATCHED_DSC_SHA256:
            raise ValueError("N66 telephony patch differs from the tested build")
    stage(stock_os_dmg, original, patched, out, replace=out.exists())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--engine", type=Path, required=True)
    ap.add_argument("--stock-os-dmg", type=Path, required=True)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--plan", action="store_true")
    args = ap.parse_args()
    prepare(args.engine.resolve(), args.stock_os_dmg.resolve(), args.work.resolve(),
            args.out.resolve(), args.plan)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, tarfile.TarError) as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        raise SystemExit(1)
