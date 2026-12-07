# Validation status

The current N66AP phone previously booted 20H392 with working touch, Wi-Fi,
camera modes, baseband (`12.00.00`), Phone app and correctly sized Settings
icons. Calls, SMS, mobile data and official activation after a clean restore
remain unverified.

The CLI's host stages were replayed in an isolated checkout using the four
official IPSWs:

- All IPSW checksums and OS image CRCs passed.
- The Plusra1n kernel was rebuilt from firmware; the N66 Mav13 graft was
  repackaged with the captured ticket and produced the same IMG4 SHA-256 as
  the kernel that booted on this device.
- The Telephony subcache patch was rebuilt from the prepared Cryptex and
  matched the verified N66 patch. Eleven native baseband masks were staged.
- Official Plus resources and the Camera capability patch were rebuilt;
  the Camera executable and dylib matched the installed, camera-mode-tested
  versions byte for byte.
- The stock SSH RamDisk source image was rebuilt and mounted. Final creation
  of a root-owned image needs a macOS administrator dialog; the isolated
  replay stopped when that dialog was not completed. An earlier device run
  completed the same reference build stage and booted its SSH RamDisk.
- The Y/N prompt adapter and firmware extractor have automated tests.
- The Command Line Tools-only path was checked on the current Intel Mac;
  the stated older macOS and Apple Silicon host versions were not exercised.
- With Xcode excluded through `DEVELOPER_DIR`, the standalone Python runtime
  bootstrapped the CLI, created a virtual environment and installed the
  pinned `pyimg4` package. A fresh N66 kernel chain rebuilt through NT7 and
  produced the pinned baseline IM4P. The Camera/Plus resource package and
  N66 Telephony patch also built with only the Command Line Tools and the
  bundled signed helper.
- The CLI created, mounted and used an APFS sparsebundle on the ExFAT USB
  disk in a separate test workspace; that test fixture was then detached
  and removed.

The full guided CLI has not been tested by erasing and reinstalling the
current device from stock iOS 15.8.8. Doing that would replace the phone's
current Data state. The installer must therefore remain labeled
**experimental** until a clean end-to-end run is observed.
