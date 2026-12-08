#!/usr/bin/env python3
"""Restart the device's already installed Sileo root bridge after a tethered boot."""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

from n66_boot_installed import check_import
from n66_install_radio_patch import RamdiskSSH, usb_forward


def start(bundle: Path, sshpass: Path) -> None:
    ecid = int(check_import(bundle)["ecid"], 16)
    matches = []
    for udid in subprocess.check_output(["idevice_id", "-l"], text=True).splitlines():
        def value(key: str) -> str:
            return subprocess.run(["ideviceinfo", "-u", udid, "-k", key],
                                  capture_output=True, text=True, timeout=8).stdout.strip()
        if (value("ProductType"), value("BuildVersion")) != ("iPhone8,2", "20H392"):
            continue
        try:
            if int(value("UniqueChipID"), 0) == ecid:
                matches.append(udid)
        except ValueError:
            continue
    if len(matches) != 1:
        raise RuntimeError("The installed N66 phone is not uniquely visible over USB")

    with usb_forward(2224, matches[0]):
        ssh = RamdiskSSH(sshpass, 2224)
        if "/dev/disk1s8 on / " not in ssh.command("/sbin/mount"):
            raise RuntimeError("The SSH target is not the installed iOS 16 system")
        ready = ssh.command("if [ -x /var/jb/usr/local/libexec/n66-rootd ] "
                            "&& [ -x /var/jb/usr/bin/apt-get ] "
                            "&& [ -x /var/jb/Applications/Sileo.app/Sileo ]; then echo ready; fi").strip()
        if ready != "ready":
            raise RuntimeError("The verified Sileo and root bridge are not installed")
        if ssh.command("if [ -S /var/run/n66_gmr.sock ]; then echo ready; fi").strip() != "ready":
            ssh.command("/var/jb/usr/local/libexec/n66-rootd --gmr-daemon", timeout=15)
        if ssh.command("if [ -S /var/run/n66_gmr.sock ]; then echo ready; fi").strip() != "ready":
            raise RuntimeError("Sileo root bridge did not start")
        print("[+] Sileo root bridge is ready on the installed N66 system.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--sshpass", required=True, type=Path)
    args = parser.parse_args()
    start(args.bundle, args.sshpass)
