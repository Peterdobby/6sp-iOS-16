# Camera capability helper

`libn71m_avgestalt.dylib` is an ad-hoc signed arm64 helper built from
[`src/libn71m_avgestalt.m`](../src/libn71m_avgestalt.m) in the MIT-licensed
yigitzra1n source. The installer checks its SHA-256 before use:

`77c978f639e553c0786fd9e07fe4d67744b6e5e0d63dc4861a821b71e2d09e86`

The tested Camera executable is rebuilt from the official iPhone 8 Plus IPSW
at install preparation time. Users do not need Xcode or an iPhoneOS SDK.

`d2255_bridge.json` stores the 384-byte ARM64 GPIO bridge emitted from
`D2255_BRIDGE_C` in `scripts/relink_baseband_mav13.py`. It was checked against
the full N66 Mav13 kernel SHA-256
`05bba045d95ed9019cb5b0952c92bf54d60b5e55141de55be505d4531e5ce2cd`.
The loader verifies both code and source hashes. Using these pinned bytes
keeps the kernel identical across host Clang versions. This is project code,
with the same MIT license as its source.
