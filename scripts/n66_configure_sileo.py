"""Install Sileo through APT on an already configured Procursus bootstrap."""

import re
from pathlib import Path

from n66_install_radio_patch import RamdiskSSH, usb_forward


PACKAGE = "org.coolstar.sileo"
APT = "/var/jb/usr/bin/apt-get"
ENV = "export PATH=/var/jb/usr/bin:/var/jb/bin:/var/jb/usr/sbin:/usr/bin:/bin:/usr/sbin:/sbin"


def installed(ssh: RamdiskSSH) -> bool:
    status = ssh.command(
        f"/var/jb/usr/bin/dpkg-query -W -f='${{Status}}' {PACKAGE} 2>/dev/null",
        check=False,
    )
    return status.strip() in ("install ok installed", "hold ok installed")


def configure(udid: str, sshpass: Path, ecid: int | None) -> None:
    if ecid is None:
        raise RuntimeError("The workspace has no verified device ECID")
    with usb_forward(2224, udid):
        ssh = RamdiskSSH(sshpass, 2224)
        if "/dev/disk1s8 on / " not in ssh.command("/sbin/mount"):
            raise RuntimeError("The installed iOS 16 system is not running")
        chosen = ssh.command("/usr/sbin/ioreg -l -w 0 -p IODeviceTree -r -n chosen")
        chip_ids = re.findall(r'"unique-chip-id"\s*=\s*<([0-9a-fA-F]{16})>', chosen)
        if len(chip_ids) != 1 or int.from_bytes(bytes.fromhex(chip_ids[0]), "little") != ecid:
            raise RuntimeError("SSH is connected to a different iPhone")

        ready = ssh.command(
            f"test -x {APT} && test -x /var/jb/usr/bin/dpkg-query && echo ready",
            check=False,
        )
        if ready.strip() != "ready":
            raise RuntimeError("A compatible Procursus bootstrap with working APT and dpkg is required")

        if installed(ssh):
            print("[+] Sileo is already installed. Keeping the existing application files.")
        else:
            print("[*] Refreshing the configured APT sources", flush=True)
            ssh.command(f"{ENV} && {APT} -o APT::Update::Error-Mode=any update", timeout=180)
            print("[*] Installing Sileo", flush=True)
            ssh.command(
                f"{ENV} && DEBIAN_FRONTEND=noninteractive {APT} "
                "-o APT::Get::AllowUnauthenticated=false -y --no-remove --no-install-recommends "
                f"install {PACKAGE}",
                timeout=300,
            )

        if not installed(ssh) or ssh.command(
                "test -x /var/jb/Applications/Sileo.app/Sileo && echo ready",
                check=False).strip() != "ready":
            raise RuntimeError("APT did not leave an installed rootless Sileo app")
        ssh.command(f"{ENV} && {APT} check", timeout=90)
        print("[+] Sileo package and APT dependencies verified.")
