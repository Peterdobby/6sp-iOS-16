# iOS 16.7.16 for iPhone 6s Plus

A command-line builder and tethered installer for iOS 16.7.16 (20H392) on
the **Samsung A9 iPhone 6s Plus** (`iPhone8,2`, `N66AP`). It uses verified
official IPSWs and captures the phone's own SEP and signing ticket.

```sh
git clone https://github.com/Peterdobby/6sp-iOS-16.git
cd 6sp-iOS-16
./n66ap.sh
```

For four locally downloaded official IPSWs:

```sh
./n66ap.sh full --firmware-dir /path/to/official-ipsws
```

See the [complete CLI guide](docs/N66AP_FULL_CLI.md) for requirements,
stage-by-stage use, DFU steps, resume behavior, and limitations.
The menu offers a numbered choice between existing official IPSWs and
downloading them. Setup asks Y/N for optional Sileo setup and for deletion
of phone APFS volumes.
An already installed N66AP phone can import its verified boot bundle with
`./n66ap.sh adopt --existing-bundle /path/to/n66ap-20H392-boot`.

## Source and credit

This project builds on the MIT-licensed
[yigitzra1n](https://github.com/yigitocak0-sys/yigitzra1n) iOS 16 port by
Yigit Ocak. Its N66AP system build engine is the BSD-3-Clause licensed
[Plusra1n](https://github.com/drift0x/plusra1n) project at commit
`e7445866a07d06470c9c1cc85aa1c8f2401da493`. Its N66 build and flashing
source is bundled and hash-checked locally. See [third-party notices](THIRD_PARTY.md).

No Apple firmware, signing tickets, or device-bound boot images are included
in this repository. They remain in the local APFS workspace.

## Current limits

This port requires a computer-assisted DFU boot after every restart.
Built-in wallpapers work; setting a Photo as wallpaper still fails. Official
activation on a fresh port installation has not been verified. Optional Sileo
setup requires an independently configured, compatible Procursus bootstrap.
See [validation status](docs/VALIDATION.md).
