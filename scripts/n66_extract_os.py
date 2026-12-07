#!/usr/bin/env python3
"""Extract one verified OS image from an official N66AP or D21AP IPSW."""

from __future__ import annotations

import argparse
import hashlib
import plistlib
import sys
import zipfile
import zlib
from pathlib import Path


def digest(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def extract(ipsw: Path, out: Path, device_class: str, build: str,
            sha1: str, plan: bool = False) -> Path:
    if digest(ipsw) != sha1.lower():
        raise ValueError("Official IPSW SHA-1 does not match the pinned source")
    with zipfile.ZipFile(ipsw) as zf:
        manifest = plistlib.loads(zf.read("BuildManifest.plist"))
        if manifest.get("ProductBuildVersion") != build:
            raise ValueError("IPSW build differs from the selected N66 source")
        identities = [i for i in manifest["BuildIdentities"]
                      if i["Info"].get("DeviceClass", "").lower() == device_class.lower()]
        members = {i["Manifest"]["OS"]["Info"]["Path"] for i in identities}
        if len(members) != 1:
            raise ValueError("IPSW does not have one OS image for the requested board")
        member = members.pop()
        info = zf.getinfo(member)
        target = out / Path(member).name
        if plan:
            print(f"Verified {device_class} {build} IPSW; OS image {member} ({info.file_size} bytes).")
            return target
        out.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if target.stat().st_size != info.file_size:
                raise ValueError("Previously extracted OS image has a different size")
            crc = 0
            with target.open("rb") as f:
                for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
                    crc = zlib.crc32(block, crc)
            if crc != info.CRC:
                raise ValueError("Previously extracted OS image failed IPSW CRC verification")
            print(f"[+] Reusing verified OS image: {target}")
            return target
        temporary = target.with_suffix(target.suffix + ".part")
        if temporary.exists():
            temporary.unlink()
        crc = 0
        try:
            with zf.open(member) as source, temporary.open("wb") as destination:
                for block in iter(lambda: source.read(8 * 1024 * 1024), b""):
                    destination.write(block)
                    crc = zlib.crc32(block, crc)
            if temporary.stat().st_size != info.file_size or crc != info.CRC:
                raise ValueError("Extracted OS image failed IPSW CRC verification")
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    print(f"[+] Extracted verified OS image: {target}")
    return target


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ipsw", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--device-class", required=True)
    ap.add_argument("--build", required=True)
    ap.add_argument("--sha1", required=True)
    ap.add_argument("--plan", action="store_true")
    args = ap.parse_args()
    extract(args.ipsw, args.out, args.device_class, args.build, args.sha1, args.plan)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        raise SystemExit(1)
