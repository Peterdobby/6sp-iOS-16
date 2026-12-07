#!/usr/bin/env python3
"""Import and boot the device-bound N66AP 20H392 bundle from a verified port."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BUNDLE = Path(os.environ.get("N66AP_BOOT_BUNDLE", str(ROOT / "build/n66ap-20H392-boot")))
IMAGES = (
    "iBSS.img4",
    "iBEC.img4",
    "devicetree.img4",
    "trustcache.img4",
    "sep.img4",
    "kernelcache.img4",
)
KERNEL_RAW_SHA256 = "05bba045d95ed9019cb5b0952c92bf54d60b5e55141de55be505d4531e5ce2cd"
SOURCE_COMMIT = "e7445866a07d06470c9c1cc85aa1c8f2401da493"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def check_bundle(folder: Path) -> dict:
    receipt = json.loads((folder / "receipt.json").read_text())
    required = {
        "stage": "ios16",
        "version": "16.7.16",
        "real_product": "iPhone8,2",
        "real_model": "n66ap",
        "cpid": "0x8000",
        "root_volume": "/dev/disk1s8",
        "kernel_raw_sha256": KERNEL_RAW_SHA256,
    }
    for key, expected in required.items():
        if receipt.get(key) != expected:
            raise ValueError(f"Bundle {key} is {receipt.get(key)!r}; expected {expected!r}")
    if not str(receipt.get("boot_args", "")).startswith("rd=disk1s8 "):
        raise ValueError("Bundle does not boot disk1s8")
    if set(receipt.get("images", {})) != set(IMAGES):
        raise ValueError("Bundle image list differs from the verified N66AP boot set")
    for name in IMAGES:
        path = folder / name
        expected_hash = receipt["images"][name].get("sha256")
        if not path.is_file() or not expected_hash or sha256(path) != expected_hash:
            raise ValueError(f"Missing or changed boot image: {path}")
    return receipt


def import_bundle(source: Path, destination: Path, gaster: Path, replace: bool) -> None:
    source, destination, gaster = source.resolve(), destination.resolve(), gaster.resolve()
    receipt = check_bundle(source)
    if not gaster.is_file() or not os.access(gaster, os.X_OK):
        raise ValueError(f"gaster is missing or not executable: {gaster}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and not replace:
        raise FileExistsError(f"Bundle already exists: {destination}; pass --replace to keep it as a backup")

    with tempfile.TemporaryDirectory(prefix=".n66-boot-", dir=destination.parent) as tmp_name:
        tmp = Path(tmp_name)
        for name in (*IMAGES, "receipt.json"):
            shutil.copyfile(source / name, tmp / name)
        shutil.copy2(gaster, tmp / "gaster")
        (tmp / "bridge.json").write_text(json.dumps({
            "schema": 1,
            "source": "Plusra1n n66ap-20H392 plus N66 Mav13 graft",
            "source_commit": SOURCE_COMMIT,
            "gaster_sha256": sha256(tmp / "gaster"),
            "receipt_sha256": sha256(tmp / "receipt.json"),
        }, indent=2) + "\n")
        check_bundle(tmp)
        if sha256(tmp / "receipt.json") != sha256(source / "receipt.json"):
            raise RuntimeError("Receipt changed while importing")
        if destination.exists():
            backup = destination.with_name(destination.name + f".backup-{int(time.time())}")
            destination.rename(backup)
            print(f"Previous bundle retained at {backup}")
        tmp.rename(destination)

    print(f"Imported N66AP {receipt['version']} boot bundle: {destination}")
    print("Device-bound IMG4 files are local build artifacts; keep the bundle private.")


def check_import(folder: Path) -> dict:
    receipt = check_bundle(folder)
    bridge = json.loads((folder / "bridge.json").read_text())
    if (bridge.get("schema") != 1 or bridge.get("source_commit") != SOURCE_COMMIT
            or bridge.get("receipt_sha256") != sha256(folder / "receipt.json")):
        raise ValueError("Import receipt changed")
    if bridge.get("gaster_sha256") != sha256(folder / "gaster"):
        raise ValueError("gaster changed after import")
    return receipt


def run_checked(command: list[str], label: str, timeout: int = 120) -> str:
    print(f"[*] {label}", flush=True)
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        detail = (result.stdout + "\n" + result.stderr).strip().splitlines()[-8:]
        raise RuntimeError(f"{label} failed ({result.returncode}):\n" + "\n".join(detail))
    return result.stdout + result.stderr


def query_dfu(irecovery: str, receipt: dict) -> str:
    output = run_checked([irecovery, "-i", receipt["ecid"], "-q"], "Checking N66AP DFU identity", 10)
    fields = dict(line.split(": ", 1) for line in output.splitlines() if ": " in line)
    expected = {"CPID": "0x8000", "BDID": "0x06", "MODE": "DFU",
                "PRODUCT": "iPhone8,2", "MODEL": "n66ap"}
    for key, value in expected.items():
        if fields.get(key) != value:
            raise RuntimeError(f"Connected device {key}={fields.get(key)!r}; expected {value!r}")
    ecid = fields.get("ECID", "")
    if not ecid or int(ecid, 16) != int(receipt["ecid"], 16):
        raise RuntimeError("Connected DFU device is not the phone bound to this boot bundle")
    return ecid


def wait_recovery(irecovery: str, ecid: str, seconds: int = 60) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = subprocess.run([irecovery, "-i", ecid, "-q"], capture_output=True, text=True, timeout=8)
        if result.returncode == 0 and "MODE: Recovery" in result.stdout:
            return
        time.sleep(1)
    raise TimeoutError("iBEC did not enter Recovery mode")


def wait_system(seconds: int, require_baseband: bool, expected_ecid: str) -> None:
    ideviceinfo = shutil.which("ideviceinfo")
    idevice_id = shutil.which("idevice_id")
    if not ideviceinfo or not idevice_id:
        print("Boot command sent. libimobiledevice is unavailable; verify iOS 16.7.16 on the phone.")
        return
    deadline = time.monotonic() + seconds
    system_seen = False
    while time.monotonic() < deadline:
        try:
            devices = subprocess.run([idevice_id, "-l"], capture_output=True,
                                     text=True, timeout=5).stdout.splitlines()
            product = version = build = baseband = ""
            for udid in devices:
                if re.fullmatch(r"[0-9a-fA-F]{40}", udid) is None:
                    continue
                selected = [ideviceinfo, "-u", udid]
                found_product = subprocess.run([*selected, "-k", "ProductType"], capture_output=True,
                                               text=True, timeout=5).stdout.strip()
                if found_product != "iPhone8,2":
                    continue
                chip = subprocess.run([*selected, "-k", "UniqueChipID"], capture_output=True,
                                      text=True, timeout=5).stdout.strip()
                try:
                    if int(chip, 0) != int(expected_ecid, 16):
                        continue
                except ValueError:
                    continue
                product = found_product
                version = subprocess.run([*selected, "-k", "ProductVersion"], capture_output=True,
                                         text=True, timeout=5).stdout.strip()
                build = subprocess.run([*selected, "-k", "BuildVersion"], capture_output=True,
                                       text=True, timeout=5).stdout.strip()
                baseband = subprocess.run([*selected, "-k", "BasebandVersion"], capture_output=True,
                                          text=True, timeout=5).stdout.strip()
                if (product, version, build) == ("iPhone8,2", "16.7.16", "20H392"):
                    break
        except subprocess.TimeoutExpired:
            product = version = build = baseband = ""
        if (product, version, build) == ("iPhone8,2", "16.7.16", "20H392"):
            system_seen = True
            if baseband or not require_baseband:
                print(f"[+] iPhone8,2 is running iOS 16.7.16 (20H392); baseband={baseband or 'not checked'}.")
                return
        time.sleep(3)
    if system_seen:
        raise TimeoutError("20H392 booted, but BasebandVersion did not appear on USB in time")
    raise TimeoutError("Boot commands were sent, but 20H392 did not appear on USB in time")


def boot(folder: Path, plan: bool, wait_seconds: int, require_baseband: bool = True) -> None:
    folder = folder.resolve()
    receipt = check_import(folder)
    if platform.system() != "Darwin":
        raise RuntimeError("This device-bound N66AP boot chain currently requires macOS")
    irecovery = shutil.which("irecovery")
    if not irecovery:
        raise FileNotFoundError("irecovery is not installed")
    steps = ["gaster pwn", "gaster reset", "send iBSS", "send iBEC", "wait for Recovery",
             "send DeviceTree", "send trustcache", "send SEP", "send kernelcache", "bootx"]
    if plan:
        print(f"Verified {receipt['version']} bundle for {receipt['real_product']} / {receipt['real_model']}.")
        print("Boot plan: " + " → ".join(steps))
        return

    if wait_seconds < 0:
        raise ValueError("--wait-seconds must be zero or positive")

    ecid = query_dfu(irecovery, receipt)
    gaster = str(folder / "gaster")
    run_checked([gaster, "pwn"], "Entering pwnDFU", 90)
    run_checked([gaster, "reset"], "Resetting pwnDFU transport", 30)

    def send(name: str, command: str | None = None) -> None:
        run_checked([irecovery, "-i", ecid, "-f", str(folder / name)], f"Sending {name}")
        if command:
            run_checked([irecovery, "-i", ecid, "-c", command], f"Applying {name}")

    send("iBSS.img4")
    time.sleep(2)
    send("iBEC.img4")
    time.sleep(2)
    wait_recovery(irecovery, ecid)
    send("devicetree.img4", "devicetree")
    send("trustcache.img4", "firmware")
    send("sep.img4", "rsepfirmware")
    send("kernelcache.img4")
    run_checked([irecovery, "-i", ecid, "-c", "bootx"], "Starting installed iOS 16.7.16")
    if wait_seconds:
        wait_system(wait_seconds, require_baseband, ecid)
    else:
        print("Boot command sent; verify the screen or USB before treating this as a successful boot.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    imp = sub.add_parser("import", help="Copy a verified device-bound boot bundle into build/")
    imp.add_argument("--from", dest="source", type=Path, required=True)
    imp.add_argument("--gaster", type=Path, required=True)
    imp.add_argument("--out", type=Path, default=DEFAULT_BUNDLE)
    imp.add_argument("--replace", action="store_true")
    for name in ("plan", "boot"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--bundle", type=Path, default=DEFAULT_BUNDLE)
        if name == "boot":
            cmd.add_argument("--wait-seconds", type=int, default=300)
            cmd.add_argument("--no-baseband-check", action="store_true")
    args = ap.parse_args()
    if args.command == "import":
        import_bundle(args.source, args.out, args.gaster, args.replace)
    else:
        boot(args.bundle, args.command == "plan", args.wait_seconds if args.command == "boot" else 0,
             not getattr(args, "no_baseband_check", False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, TimeoutError) as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        raise SystemExit(1)
