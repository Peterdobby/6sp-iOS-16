#!/usr/bin/env python3
"""Stage the N66AP telephony cache patch and stock 19H422 baseband masks."""

from __future__ import annotations

import argparse
import hashlib
import json
import plistlib
import shutil
import subprocess
import tempfile
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "build/n66ap-radio-patch"
ORIGINAL_DSC_SHA256 = "78432443358dc2ba090936a931cac88647f451eedb5a71e9b5404db9181531dd"
PATCHED_DSC_SHA256 = "2e8d5b09f2dbe116106fbedbb51a9706660c777847fa47c5d00fd654f8c141ff"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def stage(stock_dmg: Path, original_dsc: Path, patched_dsc: Path, out: Path, replace: bool) -> None:
    if sha256(original_dsc) != ORIGINAL_DSC_SHA256 or sha256(patched_dsc) != PATCHED_DSC_SHA256:
        raise ValueError("Telephony cache input or N66 patch differs from the verified 20H392 build")
    out = out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and not replace:
        raise FileExistsError(f"Radio patch already exists: {out}")

    with tempfile.TemporaryDirectory(prefix="n66_radio_", dir=out.parent) as tmp_name:
        tmp = Path(tmp_name)
        (tmp / "bbmasks").mkdir()
        shutil.copyfile(patched_dsc, tmp / "dyld_shared_cache_arm64.05")
        with tempfile.TemporaryDirectory(prefix="n66_stock_mount_", dir="/private/tmp") as mount_name:
            mount = Path(mount_name)
            subprocess.run([
                "hdiutil", "attach", "-readonly", "-noverify", "-noautoopen", "-nobrowse",
                "-mountpoint", str(mount), str(stock_dmg.resolve()),
            ], check=True, stdout=subprocess.DEVNULL)
            try:
                version = plistlib.loads((mount / "System/Library/CoreServices/SystemVersion.plist").read_bytes())
                if (version.get("ProductVersion"), version.get("ProductBuildVersion")) != ("15.8.8", "19H422"):
                    raise ValueError("Stock root image is not 15.8.8 / 19H422")
                source = mount / "usr/lib/bbmasks"
                masks = sorted(source.glob("N66_*.dmc"))
                if len(masks) != 11 or any(not p.is_file() or p.is_symlink() for p in masks):
                    raise ValueError(f"Expected 11 regular N66 baseband masks, found {len(masks)}")
                for mask in masks:
                    shutil.copyfile(mask, tmp / "bbmasks" / mask.name)
            finally:
                subprocess.run(["hdiutil", "detach", str(mount)], check=True, stdout=subprocess.DEVNULL)

        manifest = {
            "schema": 1,
            "device": "iPhone8,2/N66AP",
            "stock_build": "19H422",
            "target_build": "20H392",
            "original_dsc_sha256": ORIGINAL_DSC_SHA256,
            "patched_dsc_sha256": PATCHED_DSC_SHA256,
            "masks": {p.name: sha256(p) for p in sorted((tmp / "bbmasks").iterdir())},
        }
        (tmp / "patch.json").write_text(json.dumps(manifest, indent=2) + "\n")
        if out.exists():
            backup = out.with_name(out.name + f".backup-{int(time.time())}")
            out.rename(backup)
            print(f"Previous radio patch retained at {backup}")
        tmp.rename(out)
    print(f"Staged N66AP radio patch: {out} ({len(manifest['masks'])} stock masks)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stock-os-dmg", type=Path, required=True)
    ap.add_argument("--original-dsc", type=Path, required=True)
    ap.add_argument("--patched-dsc", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--replace", action="store_true")
    args = ap.parse_args()
    stage(args.stock_os_dmg, args.original_dsc, args.patched_dsc, args.out, args.replace)


if __name__ == "__main__":
    main()
