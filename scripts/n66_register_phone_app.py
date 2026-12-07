#!/usr/bin/env python3
"""Register the verified N66AP Phone app in mobile's LaunchServices domain."""

from __future__ import annotations

import argparse
import os
import plistlib
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from n66_install_radio_patch import RamdiskSSH, usb_forward
from n66_boot_installed import DEFAULT_BUNDLE, check_import
from n66_phone_app import DEFAULT_OUT, verify, verify_installed


def idevice_value(udid: str, key: str) -> str:
    result = subprocess.run(["ideviceinfo", "-u", udid, "-k", key], capture_output=True,
                            text=True, timeout=8)
    if result.returncode:
        raise RuntimeError(f"Cannot read {key} from the connected iPhone")
    return result.stdout.strip()


def register(ssh: RamdiskSSH, temporary: Path, package_path: Path) -> None:
    if ssh.command("/usr/sbin/sysctl -n hw.machine").strip() != "iPhone8,2":
        raise RuntimeError("SSH target is not the N66 iPhone")
    if "/dev/disk1s8 on / " not in ssh.command("/sbin/mount"):
        raise RuntimeError("The installed iOS 16 system is not running")
    tools_ready = ssh.command("if [ -x /var/jb/usr/bin/uicache ] && [ -x /var/jb/usr/bin/su ] "
                              "&& [ -x /var/jb/usr/bin/launchctl ]; then echo yes; else echo no; fi").strip()
    if tools_ready != "yes":
        raise RuntimeError("Procursus is not installed; Phone registration must wait for a supported mobile app cache")
    package = verify(package_path)
    verify_installed(ssh, package, temporary, "/Applications/MobilePhone.app")

    label = f"com.n66.phone-register.{os.getpid()}"
    stem = f"/private/var/tmp/{label}"
    plist_path, stdout_path, stderr_path = (stem + ".plist", stem + ".out", stem + ".err")
    app_command = ("/var/jb/usr/bin/uicache -p /Applications/MobilePhone.app; "
                   "/var/jb/usr/bin/uicache -l")
    properties = {"Label": label,
                  "ProgramArguments": ["/var/jb/usr/bin/su", "mobile", "-c", app_command],
                  "RunAtLoad": True, "StandardOutPath": stdout_path,
                  "StandardErrorPath": stderr_path}
    payload = plistlib.dumps(properties)
    if ssh.command(f"if [ -e {plist_path} ] || [ -e {stdout_path} ] || [ -e {stderr_path} ]; "
                   "then echo yes; else echo no; fi").strip() != "no":
        raise RuntimeError("Temporary Phone registration path already exists")
    command = [ssh.sshpass, "-e", "ssh", *ssh.options, "-p", str(ssh.port),
               "root@127.0.0.1", f"cat > {plist_path}"]
    upload = subprocess.run(command, input=payload, env=ssh.env, capture_output=True, timeout=15)
    if upload.returncode:
        raise RuntimeError("Could not upload temporary LaunchServices task")
    try:
        ssh.command(f"/var/jb/usr/bin/launchctl bootstrap user/501 {plist_path}")
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            status = ssh.command(f"/var/jb/usr/bin/launchctl print user/501/{label}")
            if "state = not running" in status:
                break
            time.sleep(1)
        else:
            raise TimeoutError("Phone registration did not finish in 45 seconds")
        listing = ssh.command(f"cat {stdout_path}")
        errors = ssh.command(f"cat {stderr_path}")
        if "last exit code = 0" not in status or errors or not re.search(
                r"^com\.apple\.mobilephone\s*:\s*/Applications/MobilePhone\.app$",
                listing, re.MULTILINE):
            raise RuntimeError(f"Phone registration did not verify: {errors[-300:]}")
        print("[+] com.apple.mobilephone is registered in mobile's app database")
    finally:
        ssh.command(f"/var/jb/usr/bin/launchctl bootout user/501/{label}", check=False)
        ssh.command(f"/var/jb/usr/bin/rm -f {plist_path} {stdout_path} {stderr_path}", check=False)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--udid", required=True)
    ap.add_argument("--sshpass", type=Path, required=True)
    ap.add_argument("--package", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--port", type=int, default=2224)
    args = ap.parse_args()
    if (idevice_value(args.udid, "ProductType"), idevice_value(args.udid, "BuildVersion"),
            idevice_value(args.udid, "ProductVersion")) != ("iPhone8,2", "20H392", "16.7.16"):
        raise RuntimeError("USB target is not the installed N66 iOS 16.7.16 system")
    if int(idevice_value(args.udid, "UniqueChipID"), 0) != int(check_import(DEFAULT_BUNDLE)["ecid"], 16):
        raise RuntimeError("USB target ECID does not match this N66 phone")
    with tempfile.TemporaryDirectory(prefix="n66_phone_live_verify_", dir="/private/tmp") as t:
        with usb_forward(args.port, args.udid):
            register(RamdiskSSH(args.sshpass, args.port), Path(t), args.package)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, TimeoutError, subprocess.TimeoutExpired) as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        raise SystemExit(1)
