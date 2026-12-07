#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
ARCH=$(uname -m)
case "$ARCH" in
  arm64|x86_64) ;;
  *) echo "Unsupported Mac architecture: $ARCH" >&2; exit 1 ;;
esac
LOCK="$ROOT/tools/python-runtime.json"
URL=$(plutil -extract "$ARCH.url" raw "$LOCK")
SUM=$(plutil -extract "$ARCH.sha256" raw "$LOCK")
CACHE="$HOME/Library/Caches/6sp-iOS-16/python"
DEST="$CACHE/$ARCH-3.12.16"
ARCHIVE="$CACHE/$SUM.tar.gz"
mkdir -p "$CACHE"
if [ -x "$DEST/bin/python3" ] && [ -f "$DEST/.source_sha256" ] && [ "$(cat "$DEST/.source_sha256")" = "$SUM" ]; then
  printf '%s\n' "$DEST/bin/python3"
  exit 0
fi
if [ ! -f "$ARCHIVE" ] || [ "$(shasum -a 256 "$ARCHIVE" | cut -d' ' -f1)" != "$SUM" ]; then
  echo "Downloading the pinned Python runtime for $ARCH..." >&2
  curl -fL --retry 3 -o "$ARCHIVE.part" "$URL" >&2
  [ "$(shasum -a 256 "$ARCHIVE.part" | cut -d' ' -f1)" = "$SUM" ] || {
    rm -f "$ARCHIVE.part"
    echo "Python runtime checksum mismatch" >&2
    exit 1
  }
  mv "$ARCHIVE.part" "$ARCHIVE"
fi
TEMP=$(mktemp -d "$CACHE/.extract.XXXXXXXX")
trap 'rm -rf "$TEMP"' EXIT HUP INT TERM
tar -xzf "$ARCHIVE" -C "$TEMP" --strip-components 1
[ -x "$TEMP/bin/python3" ] || { echo "Python runtime archive is incomplete" >&2; exit 1; }
"$TEMP/bin/python3" -c 'import sys; sys.exit(sys.version_info < (3, 10))'
printf '%s\n' "$SUM" > "$TEMP/.source_sha256"
if [ -e "$DEST" ]; then
  BACKUP="$DEST.backup.$$"
  mv "$DEST" "$BACKUP"
fi
mv "$TEMP" "$DEST"
trap - EXIT HUP INT TERM
if [ -n "${BACKUP:-}" ]; then
  rm -rf "$BACKUP"
fi
printf '%s\n' "$DEST/bin/python3"
