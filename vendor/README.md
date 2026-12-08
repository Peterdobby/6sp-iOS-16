# Bundled N66 installation engine

`plusra1n/` contains the source, profiles, resources, macOS tools and
installation code needed for the N66AP 20H392 workflow. It was copied from
[Plusra1n](https://github.com/drift0x/plusra1n) commit
`e7445866a07d06470c9c1cc85aa1c8f2401da493` under its BSD-3-Clause
license. The original `LICENSE` and `THIRD_PARTY.md` are retained inside the
directory. The installer checks every bundled file against
`plusra1n/n66-vendor.json` before copying it to an APFS work directory.

The phone-flashing implementation is included in this repository at
`plusra1n/src/plusra1n/install.py`; it is not cloned from GitHub during a
flash. Optional AssistiveTouch libraries and unrelated documentation/app
sources are excluded. Pinned helper binaries absent from the source tree may
still be fetched by the bundled engine during host preparation.
