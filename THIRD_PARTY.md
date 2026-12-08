# Third-party sources

- [yigitzra1n](https://github.com/yigitocak0-sys/yigitzra1n), MIT License,
  Copyright (c) 2026 Yigit Ocak. This repository contains derived N66AP
  kernel and userland patch code and retains the MIT notice in `LICENSE`.
- [Plusra1n](https://github.com/drift0x/plusra1n), BSD-3-Clause License,
  source revision `e7445866a07d06470c9c1cc85aa1c8f2401da493`. The
  N66 build and flashing source is included under `vendor/plusra1n/` and
  verified against its manifest before use. Its `LICENSE` and
  `THIRD_PARTY.md` are retained there. Unrelated app and documentation files
  are excluded.
- [pyimg4](https://pypi.org/project/pyimg4/) version `0.8.9`, MIT License,
  fetched into a local Python virtual environment for the Mav13 kernel
  graft. It is not vendored here.
- [python-build-standalone](https://github.com/astral-sh/python-build-standalone)
  CPython `3.12.16+20261201`, under the Python Software Foundation license.
  The launcher fetches only the active Mac architecture and checks the
  archive against `tools/python-runtime.json` when system Python is older
  than 3.10. The runtime is cached outside this repository.
- `assets/libn71m_avgestalt.dylib` is a signed build of the MIT-licensed
  yigitzra1n source in `src/libn71m_avgestalt.m`; its SHA-256 is pinned by
  the installer. It removes the need for the iPhoneOS SDK at install time.
- Four Apple IPSWs and one donor kernel are fetched from Apple or supplied
  locally, with pinned checksum checks. Apple firmware is never committed.

This project is not affiliated with Apple or the upstream maintainers.
