#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ -n "${N66AP_PYTHON:-}" ]; then
  exec "$N66AP_PYTHON" "$ROOT/scripts/n66_full_cli.py" "$@"
fi
if command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1; then
  exec python3 "$ROOT/scripts/n66_full_cli.py" "$@"
fi
PYTHON=$("$ROOT/tools/fetch-python-runtime.sh") || exit $?
exec "$PYTHON" "$ROOT/scripts/n66_full_cli.py" "$@"
