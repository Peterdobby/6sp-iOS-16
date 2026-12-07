#!/usr/bin/env python3
"""Stage and install the official 20H392 iPhone 8 Plus Phone app on N66AP."""

from __future__ import annotations

import argparse
import hashlib
import json
import plistlib
import shlex
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path, PurePosixPath

from n66_install_radio_patch import RamdiskSSH, check_ramdisk, usb_forward
from n66_firmware import verified_rootfs
from n66_remote import remote_hash


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT.parent / "work/n66-phone-overlay"
TARGET = "/mnt8/Applications/MobilePhone.app"


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def stage(ipsw: Path, dmg: Path, out: Path) -> None:
    verified_rootfs(ipsw, dmg)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="n66_phone_stage_", dir=out.parent) as t:
        tmp = Path(t)
        with tempfile.TemporaryDirectory(prefix="n66_d21_phone_", dir="/private/tmp") as mount_name:
            mount = Path(mount_name)
            subprocess.run(["hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint",
                            str(mount), str(dmg.resolve())], check=True, stdout=subprocess.DEVNULL)
            try:
                app = mount / "Applications/MobilePhone.app"
                info = plistlib.loads((app / "Info.plist").read_bytes())
                if (info.get("CFBundleIdentifier"), info.get("CFBundleExecutable"),
                        info.get("MinimumOSVersion"), info.get("UIDeviceFamily")) != (
                        "com.apple.mobilephone", "MobilePhone", "16.7", [1]):
                    raise ValueError("D21 MobilePhone.app identity changed")
                files = sorted(p for p in app.rglob("*") if p.is_file())
                if len(files) != 30 or any(p.is_symlink() for p in app.rglob("*")):
                    raise ValueError("Unexpected D21 MobilePhone.app file inventory")
                records = {p.relative_to(app).as_posix(): {"sha256": digest(p), "size": p.stat().st_size}
                           for p in files}
                archive = tmp / "MobilePhone.app.tar"
                with tarfile.open(archive, "w") as tf:
                    tf.add(app, arcname="MobilePhone.app", recursive=True)
            finally:
                subprocess.run(["hdiutil", "detach", str(mount)], check=True,
                               stdout=subprocess.DEVNULL)
        manifest = {"schema": 1, "device": "iPhone8,2 N66AP", "target_build": "20H392",
                    "d21_ipsw_sha1": "4df8ecb5b3db4c0d64ab3c910657ab5520fb9379",
                    "archive_sha256": digest(archive), "files": records}
        (tmp / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        verify(tmp)
        if out.exists():
            backup = out.with_name(out.name + f".backup-{int(time.time())}")
            out.rename(backup)
            print(f"Previous Phone package retained at {backup}")
        tmp.rename(out)
    print(f"Staged {len(records)} official D21 MobilePhone.app files at {out}")


def verify(package: Path) -> dict:
    data = json.loads((package / "manifest.json").read_text())
    if (data.get("schema"), data.get("device"), data.get("target_build"),
            data.get("d21_ipsw_sha1")) != (1, "iPhone8,2 N66AP", "20H392",
                                       "4df8ecb5b3db4c0d64ab3c910657ab5520fb9379"):
        raise ValueError("Phone package identity mismatch")
    if len(data.get("files", {})) != 30 or digest(package / "MobilePhone.app.tar") != data["archive_sha256"]:
        raise ValueError("Phone archive changed")
    with tarfile.open(package / "MobilePhone.app.tar") as tf:
        found = {}
        for member in tf.getmembers():
            path = PurePosixPath(member.name)
            if path.is_absolute() or ".." in path.parts or path.parts[0] != "MobilePhone.app":
                raise ValueError(f"Unsafe Phone archive member: {member.name}")
            if member.isdir():
                continue
            if not member.isfile():
                raise ValueError(f"Unexpected Phone archive entry: {member.name}")
            relative = PurePosixPath(*path.parts[1:]).as_posix()
            stream = tf.extractfile(member)
            if stream is None:
                raise ValueError(f"Cannot read Phone archive member: {member.name}")
            contents = stream.read()
            found[relative] = {"sha256": hashlib.sha256(contents).hexdigest(),
                               "size": len(contents)}
        if found != data["files"]:
            raise ValueError("Phone archive files differ from the verified manifest")
    return data


def install(ssh: RamdiskSSH, package: Path, data: dict, tmp: Path) -> None:
    if ssh.exists(TARGET + "/MobilePhone"):
        print("[+] MobilePhone.app already exists; verifying installed files")
        verify_installed(ssh, data, tmp)
        return
    if ssh.command(f"if [ -e {shlex.quote(TARGET)} ]; then echo yes; else echo no; fi").strip() != "no":
        raise RuntimeError("MobilePhone.app target exists but lacks the verified executable")
    staged = "/mnt8/Applications/.n66-phone-stage"
    remote_tar = "/mnt8/Applications/.n66-mobilephone.tar"
    if ssh.command(f"if [ -e {shlex.quote(staged)} ] || [ -e {shlex.quote(remote_tar)} ]; then echo yes; else echo no; fi").strip() != "no":
        raise RuntimeError("Phone staging path already exists")
    ssh.upload(package / "MobilePhone.app.tar", remote_tar)
    if remote_hash(ssh, remote_tar, tmp, "phone-archive") != data["archive_sha256"]:
        raise RuntimeError("Phone archive upload failed verification")
    ssh.command(f"/bin/mkdir {shlex.quote(staged)} && /usr/bin/tar -xf {shlex.quote(remote_tar)} -C {shlex.quote(staged)} "
                f"&& /usr/sbin/chown -R 0:80 {shlex.quote(staged + '/MobilePhone.app')}", timeout=120)
    verify_installed(ssh, data, tmp, staged + "/MobilePhone.app")
    ssh.command(f"/bin/mv {shlex.quote(staged + '/MobilePhone.app')} {shlex.quote(TARGET)} "
                f"&& /bin/rmdir {shlex.quote(staged)} && /bin/rm {shlex.quote(remote_tar)} && /bin/sync")
    verify_installed(ssh, data, tmp)
    print("[+] Installed official D21 MobilePhone.app; original target was absent")


def verify_installed(ssh: RamdiskSSH, data: dict, tmp: Path, root: str = TARGET) -> None:
    for index, (rel, spec) in enumerate(data["files"].items()):
        actual = remote_hash(ssh, root + "/" + rel, tmp, f"phone-{index}")
        if actual != spec["sha256"]:
            raise RuntimeError(f"Phone app file differs: {rel}")


def restore(ssh: RamdiskSSH, data: dict, tmp: Path) -> None:
    verify_installed(ssh, data, tmp)
    paths = set(ssh.command(f"/usr/bin/find {shlex.quote(TARGET)} -type f").splitlines())
    expected = {TARGET + "/" + rel for rel in data["files"]}
    if paths != expected:
        raise RuntimeError("Phone app contains unrecognized files; refusing to remove it")
    ssh.command(f"/bin/rm -rf {shlex.quote(TARGET)} && /bin/sync")
    print("[+] Removed only the verified N66-added Phone app")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=("stage", "plan", "install", "restore"))
    ap.add_argument("--d21-ipsw", type=Path)
    ap.add_argument("--d21-os-dmg", type=Path)
    ap.add_argument("--package", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--sshpass", type=Path)
    ap.add_argument("--udid")
    ap.add_argument("--port", type=int, default=2224)
    args = ap.parse_args()
    if args.action == "stage":
        if not args.d21_ipsw or not args.d21_os_dmg:
            raise ValueError("Staging requires --d21-ipsw and --d21-os-dmg")
        stage(args.d21_ipsw, args.d21_os_dmg, args.package)
        return
    data = verify(args.package)
    if args.action == "plan":
        print(f"Official D21 MobilePhone.app: {len(data['files'])} files; add-only on N66AP disk1s8")
        return
    if not args.sshpass:
        raise ValueError("--sshpass is required for a RamDisk action")
    with tempfile.TemporaryDirectory(prefix="n66_phone_verify_", dir="/private/tmp") as t:
        tmp = Path(t)
        with usb_forward(args.port, args.udid):
            ssh = RamdiskSSH(args.sshpass, args.port)
            check_ramdisk(ssh, tmp)
            if args.action == "install":
                install(ssh, args.package, data, tmp)
            else:
                restore(ssh, data, tmp)
            ssh.command("/sbin/umount /mnt8")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, TimeoutError, subprocess.CalledProcessError) as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        raise SystemExit(1)
