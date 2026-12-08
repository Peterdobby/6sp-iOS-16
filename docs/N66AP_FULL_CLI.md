# iOS 16.7.16 for iPhone 6s Plus

`n66ap.sh` builds and installs the iOS 16.7.16 (20H392) port for the Samsung
A9 iPhone 6s Plus (`iPhone8,2`, `N66AP`). It starts from official IPSWs and
captures the target phone's own SEP firmware and signing ticket. The installer
asks **Y/N** for optional Sileo setup and deletion of phone APFS volumes.
macOS may separately ask for
an administrator password when building a root-owned SSH RamDisk.

This installer targets **N66AP only**; N66mAP (TSMC) has a different kernel
target. A computer-assisted DFU boot is required after every power loss or
restart. Current functional limits are listed below.

## Requirements

- macOS 10.15 or newer on Intel, or macOS 11 or newer on Apple Silicon;
  Apple's Command Line Tools (`xcode-select --install`), Git, curl,
  `idevice_id` and `ideviceinfo` (`brew install libimobiledevice`).
  Full Xcode and an iPhoneOS SDK are not required. If the installed Python
  is too old, the launcher fetches a checksum-verified standalone Python
  automatically. On Apple Silicon, install Rosetta 2 if a bundled Intel-only
  tool requests it (`softwareupdate --install-rosetta`).
- A USB-A-to-Lightning connection and a phone freshly restored to stock
  iOS 15.8.8 (19H422), activated, with no passcode or important data.
- At least 45 GiB free in an APFS workspace when all four IPSWs are supplied,
  or 60 GiB when they must be downloaded. When the checkout is on ExFAT,
  the CLI creates a growing APFS sparsebundle beside it.
- Internet access, unless the four original IPSWs are already available in
  one directory. The tool verifies their pinned checksums before use.

The four firmware inputs are the N66AP 15.8.8 IPSW, iPad 5 16.7.16 IPSW,
iPhone 8 16.7.16 IPSW, and iPhone 8 Plus 16.7.16 IPSW. The first three are
pinned by the Plusra1n N66AP profile. The Plus IPSW is verified against SHA-1
`4df8ecb5b3db4c0d64ab3c910657ab5520fb9379` and supplies the 5.5-inch
resources and Phone app. The Mav13 kernel graft also fetches a pinned official
iPad Pro 9.7-inch donor kernel.

## Start

```sh
git clone https://github.com/Peterdobby/6sp-iOS-16.git
cd 6sp-iOS-16
./n66ap.sh
```

Or use a direct command:

```sh
./n66ap.sh full --firmware-dir /path/to/official-ipsws
```

Without `--firmware-dir`, the menu offers a numbered choice between an
existing four-IPSW folder and downloading missing IPSWs. Use `--workspace`
to choose an existing APFS directory. The default workspace is beside the
checkout; on ExFAT the CLI creates and mounts an APFS sparsebundle.

The main menu has Build and install, Tethered boot, Show progress, and
Advanced steps. Build and install resumes from saved progress, so rerun option
1 after a failure. Advanced steps offers individual preparation and install
stages when needed.
Run the same stage again after a failure; completed stages and verified
artifacts are reused, including the stock SSH RamDisk. A completed firmware
preparation skips the firmware-source question. `./n66ap.sh status` shows progress.
If the installation stopped while the 20H392 installer RamDisk is still
running, rerun the command without rebooting. The installer verifies its
version, ECID and ramdisk root before resuming; another DFU boot is unnecessary.

### Optional Sileo setup

Before writing to the phone, the installer asks `Set up Sileo on an existing
Procursus bootstrap after first boot? [Y/N]`. It saves the choice for retries.
With Y, the installer checks the phone after the first successful iOS boot. It
uses the device's configured APT sources to install Sileo when absent and
verifies the package and its dependencies. An existing Sileo installation is
left installed without reinstalling or updating it.

This requires a compatible Procursus bootstrap with working APT and dpkg.
If that environment is missing, iOS installation still finishes and Sileo
setup is marked pending. After setting up Procursus independently, use
`./n66ap.sh configure-sileo` or **Advanced steps → Set up Sileo** on the running
phone. N skips the automatic setup. APT package verification does not test
the Home Screen icon or package installation from inside the app.

### Use a previously installed N66AP phone

A fresh CLI workspace has no installation record. If this phone already has
the port installed, import its existing **device-bound** boot bundle once:

```sh
./n66ap.sh adopt --existing-bundle /path/to/n66ap-20H392-boot
./n66ap.sh boot
```

The bundle's images, receipt, board and ECID are checked before import.
The Tethered boot option also uses a verified bundle found in the
sibling `upstream/build/n66ap-20H392-boot` directory. When USB lockdown does
not enumerate, the CLI records only that boot commands were sent; it does not
claim the boot succeeded. The bundle is private and is
never uploaded to GitHub.

Use a separate `--workspace` for each N66AP phone. A workspace is bound to
one captured ECID; the same `--firmware-dir` can be shared by several phones.
If a workspace has only imported an older phone's boot bundle and has never
captured native device data, starting an installation on another N66AP saves
the imported bundle and progress under `saved-phones/` before binding the new
phone. Verified official firmware and the phone-free stock RamDisk are reused.
Once native device data has been captured, an ECID mismatch requires a separate
workspace; the error prints the command to use.

If the Phone icon is absent after Setup Assistant and this phone already has
a Procursus rootless bootstrap, run `./n66ap.sh register-phone`. It verifies
the staged app, enters mobile's LaunchServices domain, registers the icon,
then removes its temporary task. This command does not install Procursus.

## What the full run does

1. Copies the bundled, hash-checked [Plusra1n](https://github.com/drift0x/plusra1n)
   N66 source at commit `e7445866a07d06470c9c1cc85aa1c8f2401da493`
   into the APFS workspace. It verifies official IPSWs and extracts the
   N66AP and Plus OS images. Official firmware and device artifacts stay
   outside Git; the licensed build and flashing source is included here.
2. Rebuilds the N66 kernel chain and stock SSH RamDisk. After you enter DFU,
   it boots that RamDisk and captures the device-bound SEP, ticket and native
   hardware resources.
3. Grafts the verified Mav13 drivers into the kernel, repacks it with its
   original KPP trailer and the captured ticket, then builds the 20H392
   installer RamDisk, full boot chain, RootFS and Cryptex media.
4. Rebuilds the N66 Telephony cache patch from the fresh Cryptex, collects
   11 native baseband masks, and stages official Plus screen resources, N66
   camera configuration and `MobilePhone.app`.
5. After another DFU entry, the bundled N66 installer writes the new system
   to `disk1s8`, its Cryptexes and Preboot,
   then applies the N66 radio, camera, screen and Phone patches. Original
   stock volumes are retained unless the engine explicitly needs to reclaim
   space on a 16 GB phone and you answer Y.
6. After the final DFU entry, boots the installed iOS 16 system and checks
   iPhone8,2 / 20H392 / baseband over USB. Complete Setup Assistant on the
   phone. Later tethered boots use `./n66ap.sh boot`.

The tool never includes Apple firmware, signing tickets or a device-bound
IMG4 bundle in Git. Artifacts stay in the local APFS workspace. The port
work is derived in part from [yigitzra1n](https://github.com/yigitocak0-sys/yigitzra1n)
(MIT, Yigit Ocak) and includes the licensed
[Plusra1n](https://github.com/drift0x/plusra1n) N66AP build engine
(BSD-3-Clause) bundled at the commit above. See both projects' license and
third-party notices.

## Current validation and limits

- The fresh host-side Prepare stage was replayed from the four official
  IPSWs. The N66 kernel was repackaged in an isolated workspace and matched
  the previously booted IMG4 SHA-256 exactly. The Telephony patch and Plus
  resources were rebuilt and checked against their installed versions.
- The stock SSH RamDisk build was also replayed from official firmware. Its
  HFS image mounted successfully through `/private/tmp`; final creation of
  a root-owned RamDisk requires a macOS administrator dialog and was not
  completed during the unattended replay.
- The installed phone previously booted to the home screen with working
  touch, Wi-Fi, camera modes, Phone app, corrected Settings icons and a live
  baseband. The guided CLI has **not** been tested by erasing and reinstalling
  that phone from scratch; such a test would destroy its current Data state.
- The Photos wallpaper workflow still fails. Built-in wallpaper works.
  Official Apple activation on a clean port install remains unverified;
  the current device needed a manual activation-file workaround.
- A clean stock restore may have no Procursus bootstrap. The Sileo option is
  an APT package setup step. Kernel jailbreak and tweak injection have not
  been validated on this port.

Returning to stock after first-boot Data migration requires a full restore.
Do not boot the migrated Data volume with stock iOS 15.
