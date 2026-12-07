"""Verify the official D21 20H392 IPSW and extracted OS image."""

from __future__ import annotations

import hashlib
import plistlib
import zipfile
import zlib
from pathlib import Path


D21_IPSW_SHA1 = "4df8ecb5b3db4c0d64ab3c910657ab5520fb9379"


def file_hash(path: Path, algorithm: str) -> str:
    h = hashlib.new(algorithm)
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def verified_rootfs(ipsw: Path, dmg: Path) -> None:
    if file_hash(ipsw, "sha1") != D21_IPSW_SHA1:
        raise ValueError("D21 IPSW SHA-1 does not match the pinned official 20H392 source")
    with zipfile.ZipFile(ipsw) as zf:
        manifest = plistlib.loads(zf.read("BuildManifest.plist"))
        identities = [x for x in manifest["BuildIdentities"]
                      if x["Info"].get("DeviceClass", "").lower() == "d21ap"]
        if (manifest.get("ProductVersion"), manifest.get("ProductBuildVersion")) != ("16.7.16", "20H392"):
            raise ValueError("D21 IPSW is not build 20H392")
        if "iPhone10,2" not in manifest.get("SupportedProductTypes", []) or not identities:
            raise ValueError("IPSW does not contain D21AP")
        member = identities[0]["Manifest"]["OS"]["Info"]["Path"]
        info = zf.getinfo(member)
        if dmg.name != Path(member).name or dmg.stat().st_size != info.file_size:
            raise ValueError("Extracted D21 OS image does not match the IPSW member")
        crc = 0
        with dmg.open("rb") as f:
            for block in iter(lambda: f.read(1024 * 1024), b""):
                crc = zlib.crc32(block, crc)
        if crc != info.CRC:
            raise ValueError("Extracted D21 OS image failed ZIP CRC verification")
