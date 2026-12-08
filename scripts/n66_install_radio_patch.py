#!/usr/bin/env python3
"""Install or restore the N66AP telephony cache and baseband masks from SSHRD."""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from n66_stage_radio_patch import DEFAULT_OUT, ORIGINAL_DSC_SHA256, PATCHED_DSC_SHA256, sha256
from n66_boot_installed import DEFAULT_BUNDLE, check_import


DSC = "/mnt8/System/Library/Caches/com.apple.dyld/dyld_shared_cache_arm64.05"
BACKUP = DSC + ".n66ap-orig"
MASK_DIR = "/mnt8/usr/lib/bbmasks"


def verify_patch(folder: Path) -> dict:
    manifest = json.loads((folder / "patch.json").read_text())
    if (manifest.get("schema"), manifest.get("device"), manifest.get("stock_build"),
            manifest.get("target_build"), manifest.get("original_dsc_sha256"),
            manifest.get("patched_dsc_sha256")) != (
            1, "iPhone8,2/N66AP", "19H422", "20H392", ORIGINAL_DSC_SHA256, PATCHED_DSC_SHA256):
        raise ValueError("Radio patch manifest does not match the pinned N66AP build")
    masks = manifest.get("masks", {})
    if len(masks) != 11 or any(
        Path(n).name != n or ".." in n or not n.startswith("N66_") or not n.endswith(".dmc")
        for n in masks
    ):
        raise ValueError("Expected 11 N66 baseband masks")
    if sha256(folder / "dyld_shared_cache_arm64.05") != PATCHED_DSC_SHA256:
        raise ValueError("Patched telephony cache changed")
    for name, digest in masks.items():
        if sha256(folder / "bbmasks" / name) != digest:
            raise ValueError(f"Stock N66 mask changed: {name}")
    return manifest


@contextmanager
def usb_forward(port: int, udid: str | None = None):
    iproxy = shutil.which("iproxy")
    if not iproxy:
        raise FileNotFoundError("iproxy is not installed")
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            raise RuntimeError(f"Local port {port} is already in use")
    except ConnectionRefusedError:
        pass
    command = [iproxy]
    if udid:
        command.extend(["-u", udid])
    command.append(f"{port}:22")
    proc = subprocess.Popen(command, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    try:
        for _ in range(30):
            if proc.poll() is not None:
                raise RuntimeError("iproxy exited before SSH forwarding was ready")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                    break
            except OSError:
                time.sleep(0.2)
        else:
            raise TimeoutError("iproxy did not open the local SSH port")
        yield
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()


class RamdiskSSH:
    def __init__(self, sshpass: Path, port: int):
        if not sshpass.is_file() or not os.access(sshpass, os.X_OK):
            raise FileNotFoundError(f"sshpass is missing: {sshpass}")
        self.sshpass = str(sshpass)
        self.port = port
        self.options = ["-F", "/dev/null", "-o", "StrictHostKeyChecking=no",
                        "-o", "UserKnownHostsFile=/dev/null", "-o", "ConnectTimeout=8"]
        self.env = os.environ.copy()
        self.env.setdefault("SSHPASS", "alpine")

    def command(self, command: str, check: bool = True, timeout: int = 60) -> str:
        args = [self.sshpass, "-e", "ssh", *self.options, "-p", str(self.port),
                "root@127.0.0.1", command]
        result = subprocess.run(args, env=self.env, capture_output=True, text=True, timeout=timeout)
        if check and result.returncode:
            raise RuntimeError(f"SSH command failed ({result.returncode}): {result.stderr[-400:]}")
        return result.stdout

    def upload(self, source: Path, target: str) -> None:
        args = [self.sshpass, "-e", "scp", "-O", *self.options, "-P", str(self.port),
                str(source.resolve()), f"root@127.0.0.1:{shlex.quote(target)}"]
        result = subprocess.run(args, env=self.env, capture_output=True, text=True, timeout=180)
        if result.returncode:
            raise RuntimeError(f"SCP upload failed: {result.stderr[-400:]}")

    def download(self, source: str, target: Path) -> None:
        # Legacy SCP checks the quoted request against the unquoted returned basename.
        # The caller selects one exact path and verifies its content hash after transfer.
        args = [self.sshpass, "-e", "scp", "-O", "-T", *self.options, "-P", str(self.port),
                f"root@127.0.0.1:{shlex.quote(source)}", str(target.resolve())]
        result = subprocess.run(args, env=self.env, capture_output=True, text=True, timeout=180)
        if result.returncode:
            raise RuntimeError(f"SCP download failed: {result.stderr[-400:]}")

    def exists(self, path: str) -> bool:
        result = self.command(f"if [ -f {shlex.quote(path)} ]; then echo yes; else echo no; fi").strip()
        if result not in ("yes", "no"):
            raise RuntimeError(f"Could not inspect {path}")
        return result == "yes"


def check_ramdisk(ssh: RamdiskSSH, tmp: Path) -> None:
    if ssh.command("/usr/sbin/sysctl -n hw.machine").strip() != "iPhone8,2":
        raise RuntimeError("SSH target is not iPhone8,2")
    mounts = ssh.command("/sbin/mount")
    if "/dev/disk1s8 on / " in mounts:
        raise RuntimeError("Refusing to modify the live iOS system; boot the 20H392 SSH RamDisk")
    if " on / (hfs," not in mounts and " on / (apfs," not in mounts:
        raise RuntimeError("SSH target does not have a RamDisk root")
    version = ssh.command("/usr/bin/sw_vers")
    if "16.7.16" not in version or "20H392" not in version:
        raise RuntimeError("SSH target is not the 20H392 installation RamDisk")
    chosen = ssh.command("/usr/sbin/ioreg -l -w 0 -p IODeviceTree -r -n chosen")
    chosen = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", chosen)
    chip = re.search(r'"unique-chip-id"\s*=\s*<([0-9a-fA-F]{16})>', chosen)
    if not chip:
        raise RuntimeError("RamDisk did not publish a unique chip ID")
    receipt = check_import(DEFAULT_BUNDLE)
    actual_ecid = int.from_bytes(bytes.fromhex(chip.group(1)), "little")
    if actual_ecid != int(receipt["ecid"], 16):
        raise RuntimeError("RamDisk is running on a different iPhone")
    if "/dev/disk1s8 on /mnt8 " not in mounts:
        if " on /mnt8 " in mounts:
            raise RuntimeError("/mnt8 is occupied by another volume")
        ssh.command("/bin/mkdir -p /mnt8 && /sbin/mount_apfs -o rw /dev/disk1s8 /mnt8")
    version_path = tmp / "SystemVersion.plist"
    ssh.download("/mnt8/System/Library/CoreServices/SystemVersion.plist", version_path)
    system = plistlib.loads(version_path.read_bytes())
    if (system.get("ProductVersion"), system.get("ProductBuildVersion")) != ("16.7.16", "20H392"):
        raise RuntimeError("Mounted disk1s8 is not 16.7.16 / 20H392")


def install(ssh: RamdiskSSH, patch: Path, manifest: dict, tmp: Path) -> None:
    current = tmp / "current.dsc"
    ssh.download(DSC, current)
    current_hash = sha256(current)
    if current_hash not in (ORIGINAL_DSC_SHA256, PATCHED_DSC_SHA256):
        raise RuntimeError(f"Installed telephony cache differs from the expected build: {current_hash}")
    if ssh.exists(BACKUP):
        backup = tmp / "backup.dsc"
        ssh.download(BACKUP, backup)
        if sha256(backup) != ORIGINAL_DSC_SHA256:
            raise RuntimeError("Existing radio patch backup is not the original telephony cache")
    elif current_hash == ORIGINAL_DSC_SHA256:
        ssh.command(f"/bin/cp -p {shlex.quote(DSC)} {shlex.quote(BACKUP)} && /bin/sync")
        backup = tmp / "backup.dsc"
        ssh.download(BACKUP, backup)
        if sha256(backup) != ORIGINAL_DSC_SHA256:
            raise RuntimeError("Newly created telephony cache backup did not verify")
        print("[+] Preserved original telephony cache on disk1s8")
    else:
        raise RuntimeError("Patched cache has no original backup; refusing to proceed")

    if current_hash == ORIGINAL_DSC_SHA256:
        uploaded = DSC + ".n66ap-new"
        ssh.upload(patch / "dyld_shared_cache_arm64.05", uploaded)
        check = tmp / "uploaded.dsc"
        ssh.download(uploaded, check)
        if sha256(check) != PATCHED_DSC_SHA256:
            raise RuntimeError("Uploaded telephony cache did not verify")
        ssh.command(f"/usr/sbin/chown 0:0 {shlex.quote(uploaded)} && /bin/chmod 755 {shlex.quote(uploaded)} "
                    f"&& /bin/mv {shlex.quote(uploaded)} {shlex.quote(DSC)} && /bin/sync")
        print("[+] Installed N66AP telephony profile")
    else:
        print("[+] N66AP telephony profile already installed")

    ssh.command(f"/bin/mkdir -p {MASK_DIR}")
    for name, digest in sorted(manifest["masks"].items()):
        target = f"{MASK_DIR}/{name}"
        if ssh.exists(target):
            existing = tmp / (name + ".existing")
            ssh.download(target, existing)
            if sha256(existing) != digest:
                raise RuntimeError(f"Existing N66 mask differs from stock: {name}")
            continue
        ssh.upload(patch / "bbmasks" / name, target)
        check = tmp / (name + ".check")
        ssh.download(target, check)
        if sha256(check) != digest:
            raise RuntimeError(f"Uploaded N66 mask did not verify: {name}")
        ssh.command(f"/usr/sbin/chown 0:0 {shlex.quote(target)} && /bin/chmod 644 {shlex.quote(target)}")
    ssh.command("/bin/sync")
    print(f"[+] Installed {len(manifest['masks'])} stock N66 baseband masks")


def restore(ssh: RamdiskSSH, manifest: dict, tmp: Path) -> None:
    if not ssh.exists(BACKUP):
        raise RuntimeError("No original telephony cache backup exists")
    backup = tmp / "backup.dsc"
    ssh.download(BACKUP, backup)
    if sha256(backup) != ORIGINAL_DSC_SHA256:
        raise RuntimeError("Backup cache hash does not match the original")
    current = tmp / "current.dsc"
    ssh.download(DSC, current)
    if sha256(current) != PATCHED_DSC_SHA256:
        raise RuntimeError("Installed cache is not the expected N66 patch; refusing restore")
    for name, digest in manifest["masks"].items():
        target = f"{MASK_DIR}/{name}"
        if ssh.exists(target):
            check = tmp / (name + ".check")
            ssh.download(target, check)
            if sha256(check) != digest:
                raise RuntimeError(f"N66 mask changed since installation: {name}")
    ssh.command(f"/bin/cp -p {shlex.quote(BACKUP)} {shlex.quote(DSC)} && /bin/sync")
    for name in manifest["masks"]:
        ssh.command(f"/bin/rm -f {shlex.quote(MASK_DIR + '/' + name)}")
    ssh.command("/bin/sync")
    print("[+] Restored original telephony cache and removed only the staged N66 masks")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=("install", "restore"))
    ap.add_argument("--patch-dir", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--sshpass", type=Path, required=True)
    ap.add_argument("--port", type=int, default=2223)
    ap.add_argument("--udid", help="usbmuxd device ID when more than one Apple device is connected")
    args = ap.parse_args()
    manifest = verify_patch(args.patch_dir)
    with tempfile.TemporaryDirectory(prefix="n66_radio_verify_", dir="/private/tmp") as tmp_name:
        with usb_forward(args.port, args.udid):
            ssh = RamdiskSSH(args.sshpass, args.port)
            check_ramdisk(ssh, Path(tmp_name))
            if args.action == "install":
                install(ssh, args.patch_dir, manifest, Path(tmp_name))
            else:
                restore(ssh, manifest, Path(tmp_name))
            try:
                ssh.command("/sbin/umount /mnt8")
            except RuntimeError:
                print("[!] /mnt8 is busy; it will be unmounted on the next DFU boot")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, TimeoutError) as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        raise SystemExit(1)
