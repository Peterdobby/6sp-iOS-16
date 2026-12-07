#!/usr/bin/env python3
"""Build and install the tested N66 camera and Plus-screen resources from IPSWs."""

from __future__ import annotations

import argparse
import hashlib
import json
import plistlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path, PurePosixPath

from n66_install_radio_patch import RamdiskSSH, check_ramdisk, usb_forward
from n66_firmware import verified_rootfs
from n66_remote import remote_hash


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "build/n66ap-cli-extras"
CAMERA = "Applications/Camera.app/Camera"
CAMERA_ORIGINAL_SHA256 = "a0516cafe47507e80aabd60402983b7c279cb00d6c1da94303bbde1bd72a49ee"
SETTINGS_ARTWORK = "System/Library/PrivateFrameworks/Preferences.framework/iconCache@3x.artwork"
SETTINGS_ARTWORK_SHA256 = "f1b9c991adc8a2a631c6af837516f8bdb966d2c3586d7083c8fb5e9c9d2c4e32"
DYLIB = "libn71m_avgestalt.dylib"


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def records_for(files: list[Path], mount: Path, stage: Path, group: str) -> dict:
    records = {}
    for source in files:
        if not source.is_file() or source.is_symlink():
            raise ValueError(f"Source resource is not a regular file: {source}")
        relative = source.relative_to(mount).as_posix()
        target = stage / group / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        records[relative] = {"sha256": digest(target), "size": target.stat().st_size}
    return records


def stage(ipsw: Path, d21_dmg: Path, stock_dmg: Path, output: Path) -> None:
    verified_rootfs(ipsw, d21_dmg)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="n66_cli_extras_", dir=output.parent) as t:
        tmp = Path(t)
        with tempfile.TemporaryDirectory(prefix="n66_cli_d21_", dir="/private/tmp") as m:
            mount = Path(m)
            subprocess.run(["hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint",
                            str(mount), str(d21_dmg.resolve())], check=True,
                           stdout=subprocess.DEVNULL)
            try:
                wallpaper = mount / "Library/Wallpaper/Collections"
                wallpapers = [p for p in wallpaper.rglob("*") if p.is_file() and "414w-736h@3x" in p.as_posix()]
                mobile = mount / "System/Library/PrivateFrameworks/MobileIcons.framework"
                icons = [p for p in mobile.rglob("*") if p.is_file() and "@3x" in p.name]
                settings = mount / "System/Library/PrivateFrameworks/Settings/GeneralSettingsUI.framework"
                settings_icons = [p for p in settings.glob("*@3x.png") if p.is_file()]
                if (len(wallpapers), len(icons), len(settings_icons)) != (57, 26, 3):
                    raise ValueError("Verified Plus wallpaper/icon inventory changed")
                d21_files = [*wallpapers, *icons, *settings_icons, mount / SETTINGS_ARTWORK]
                d21_records = records_for(d21_files, mount, tmp, "d21")
                if d21_records[SETTINGS_ARTWORK]["sha256"] != SETTINGS_ARTWORK_SHA256:
                    raise ValueError("Official Plus Settings artwork changed")
                original = mount / CAMERA
                if digest(original) != CAMERA_ORIGINAL_SHA256:
                    raise ValueError("Official D21 Camera executable changed")
                shutil.copyfile(original, tmp / "Camera.original")
                entitlement = subprocess.run(["codesign", "-d", "--entitlements", ":-", str(original)],
                                             capture_output=True, check=True).stdout
                plistlib.loads(entitlement)
                (tmp / "Camera.entitlements.plist").write_bytes(entitlement)
            finally:
                subprocess.run(["hdiutil", "detach", str(mount)], check=True,
                               stdout=subprocess.DEVNULL)
        with tempfile.TemporaryDirectory(prefix="n66_cli_stock_", dir="/private/tmp") as m:
            mount = Path(m)
            subprocess.run(["hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint",
                            str(mount), str(stock_dmg.resolve())], check=True,
                           stdout=subprocess.DEVNULL)
            try:
                version = plistlib.loads((mount / "System/Library/CoreServices/SystemVersion.plist").read_bytes())
                if (version.get("ProductVersion"), version.get("ProductBuildVersion")) != ("15.8.8", "19H422"):
                    raise ValueError("Native N66 camera resources are not from stock 19H422")
                roots = (mount / "System/Library/PrivateFrameworks/ACTFramework.framework/N66",
                         mount / "System/Library/Frameworks/MediaToolbox.framework/N66")
                files = [p for root in roots for p in root.rglob("*") if p.is_file()]
                if len(files) != 23:
                    raise ValueError("Expected 23 native N66 camera resources")
                stock_records = records_for(files, mount, tmp, "stock")
            finally:
                subprocess.run(["hdiutil", "detach", str(mount)], check=True,
                               stdout=subprocess.DEVNULL)
        dylib = tmp / DYLIB
        sdk = subprocess.check_output(["xcrun", "--sdk", "iphoneos", "--show-sdk-path"],
                                      text=True).strip()
        subprocess.run(["clang", "-isysroot", sdk, "-target", "arm64-apple-ios15.0",
                        "-O2", "-Wall", "-Wextra", "-dynamiclib", "-framework", "Foundation",
                        "-install_name", "/usr/lib/" + DYLIB,
                        str(ROOT / "src/libn71m_avgestalt.m"), "-o", str(dylib)], check=True)
        subprocess.run(["codesign", "-f", "-s", "-", str(dylib)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        patched = tmp / "Camera.patched"
        subprocess.run([sys.executable, str(ROOT / "scripts/inject_dylib.py"),
                        str(tmp / "Camera.original"), "/usr/lib/" + DYLIB, str(patched)], check=True)
        subprocess.run(["codesign", "-f", "-s", "-", "-i", "com.apple.camera", "--entitlements",
                        str(tmp / "Camera.entitlements.plist"), str(patched)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["codesign", "-v", "--strict", str(patched)], check=True)
        manifest = {"schema": 1, "device": "iPhone8,2 N66AP", "build": "20H392",
                    "d21_ipsw_sha1": "4df8ecb5b3db4c0d64ab3c910657ab5520fb9379",
                    "d21_files": d21_records, "stock_files": stock_records,
                    "camera_original_sha256": CAMERA_ORIGINAL_SHA256,
                    "camera_patched_sha256": digest(patched), "dylib_sha256": digest(dylib),
                    "entitlements_sha256": digest(tmp / "Camera.entitlements.plist")}
        (tmp / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        verify(tmp)
        if output.exists():
            backup = output.with_name(output.name + f".backup-{int(time.time())}")
            output.rename(backup)
            print(f"Previous extras retained at {backup}")
        tmp.rename(output)
    print(f"[+] Staged N66 CLI extras: {output}")


def verify(package: Path) -> dict:
    data = json.loads((package / "manifest.json").read_text())
    if (data.get("schema"), data.get("device"), data.get("build"), data.get("d21_ipsw_sha1")) != (
            1, "iPhone8,2 N66AP", "20H392", "4df8ecb5b3db4c0d64ab3c910657ab5520fb9379"):
        raise ValueError("N66 CLI extras manifest changed")
    if len(data.get("d21_files", {})) != 87 or len(data.get("stock_files", {})) != 23:
        raise ValueError("N66 CLI extras file inventory changed")
    for group, files in (("d21", data["d21_files"]), ("stock", data["stock_files"])):
        for relative, spec in files.items():
            path = PurePosixPath(relative)
            if path.is_absolute() or ".." in path.parts or not relative.startswith((
                    "Library/Wallpaper/Collections/", "System/Library/PrivateFrameworks/MobileIcons.framework/",
                    "System/Library/PrivateFrameworks/Settings/GeneralSettingsUI.framework/",
                    "System/Library/PrivateFrameworks/Preferences.framework/iconCache@3x.artwork",
                    "System/Library/PrivateFrameworks/ACTFramework.framework/N66/",
                    "System/Library/Frameworks/MediaToolbox.framework/N66/")):
                raise ValueError(f"Unsafe N66 resource path: {relative}")
            source = package / group / relative
            if not source.is_file() or digest(source) != spec["sha256"]:
                raise ValueError(f"N66 resource changed: {relative}")
    if data["d21_files"].get(SETTINGS_ARTWORK, {}).get("sha256") != SETTINGS_ARTWORK_SHA256:
        raise ValueError("Plus Settings artwork changed")
    for name, key in (("Camera.original", "camera_original_sha256"),
                      ("Camera.patched", "camera_patched_sha256"),
                      (DYLIB, "dylib_sha256"),
                      ("Camera.entitlements.plist", "entitlements_sha256")):
        if digest(package / name) != data[key]:
            raise ValueError(f"Camera candidate changed: {name}")
    if data["camera_original_sha256"] != CAMERA_ORIGINAL_SHA256:
        raise ValueError("Original Camera executable hash changed")
    return data


def install(ssh: RamdiskSSH, package: Path, data: dict, tmp: Path) -> None:
    for group, files in (("d21", data["d21_files"]), ("stock", data["stock_files"])):
        for index, (relative, spec) in enumerate(files.items()):
            target = "/mnt8/" + relative
            if ssh.exists(target):
                if remote_hash(ssh, target, tmp, f"{group}-{index}-existing") != spec["sha256"]:
                    raise RuntimeError(f"Existing N66 resource differs: {relative}")
                continue
            ssh.command(f"/bin/mkdir -p {shlex.quote(target.rsplit('/', 1)[0])}")
            ssh.upload(package / group / relative, target)
            if remote_hash(ssh, target, tmp, f"{group}-{index}-uploaded") != spec["sha256"]:
                raise RuntimeError(f"N66 resource upload differs: {relative}")
            ssh.command(f"/usr/sbin/chown 0:0 {shlex.quote(target)} && /bin/chmod 644 {shlex.quote(target)}")
    dylib_target = "/mnt8/usr/lib/" + DYLIB
    if ssh.exists(dylib_target):
        if remote_hash(ssh, dylib_target, tmp, "camera-dylib-existing") != data["dylib_sha256"]:
            raise RuntimeError("Camera capability dylib differs")
    else:
        ssh.upload(package / DYLIB, dylib_target)
        if remote_hash(ssh, dylib_target, tmp, "camera-dylib-uploaded") != data["dylib_sha256"]:
            raise RuntimeError("Camera dylib upload differs")
        ssh.command(f"/usr/sbin/chown 0:0 {shlex.quote(dylib_target)} && /bin/chmod 755 {shlex.quote(dylib_target)}")
    target = "/mnt8/" + CAMERA
    backup = target + ".n66ap-cli-orig"
    original, patched = data["camera_original_sha256"], data["camera_patched_sha256"]
    current = remote_hash(ssh, target, tmp, "camera-current")
    if current not in (original, patched):
        raise RuntimeError("Camera executable differs from verified 20H392 source")
    if ssh.exists(backup):
        if remote_hash(ssh, backup, tmp, "camera-backup") != original:
            raise RuntimeError("Camera original backup changed")
    elif current == original:
        ssh.command(f"/bin/cp -p {shlex.quote(target)} {shlex.quote(backup)} && /bin/sync")
        if remote_hash(ssh, backup, tmp, "camera-backup") != original:
            raise RuntimeError("Camera backup failed verification")
    else:
        raise RuntimeError("Patched Camera has no original backup")
    if current == original:
        staged = target + ".n66ap-cli-new"
        ssh.upload(package / "Camera.patched", staged)
        if remote_hash(ssh, staged, tmp, "camera-uploaded") != patched:
            raise RuntimeError("Camera executable upload differs")
        ssh.command(f"/usr/sbin/chown 0:0 {shlex.quote(staged)} && /bin/chmod 755 {shlex.quote(staged)} "
                    f"&& /bin/mv {shlex.quote(staged)} {shlex.quote(target)} && /bin/sync")
    print(f"[+] Installed {len(data['d21_files'])} Plus and {len(data['stock_files'])} N66 resources; Camera modes patched")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=("stage", "plan", "install"))
    ap.add_argument("--d21-ipsw", type=Path)
    ap.add_argument("--d21-os-dmg", type=Path)
    ap.add_argument("--stock-os-dmg", type=Path)
    ap.add_argument("--package", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--sshpass", type=Path)
    ap.add_argument("--udid")
    ap.add_argument("--port", type=int, default=2224)
    args = ap.parse_args()
    if args.action == "stage":
        if not args.d21_ipsw or not args.d21_os_dmg or not args.stock_os_dmg:
            raise ValueError("Staging needs D21 IPSW, D21 OS image and native N66 OS image")
        stage(args.d21_ipsw, args.d21_os_dmg, args.stock_os_dmg, args.package)
        return
    data = verify(args.package)
    if args.action == "plan":
        print(f"N66AP extras: {len(data['d21_files'])} Plus resources, {len(data['stock_files'])} native camera files, Camera patch")
        return
    if not args.sshpass:
        raise ValueError("--sshpass is required to install from SSH RamDisk")
    with tempfile.TemporaryDirectory(prefix="n66_cli_extra_verify_", dir="/private/tmp") as t:
        tmp = Path(t)
        with usb_forward(args.port, args.udid):
            ssh = RamdiskSSH(args.sshpass, args.port)
            check_ramdisk(ssh, tmp)
            install(ssh, args.package, data, tmp)
            ssh.command("/sbin/umount /mnt8")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, TimeoutError, subprocess.CalledProcessError) as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        raise SystemExit(1)
