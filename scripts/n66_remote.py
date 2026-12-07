"""Small hash helper for verified N66AP SSH RamDisk transfers."""

from __future__ import annotations

import hashlib
from pathlib import Path

from n66_install_radio_patch import RamdiskSSH


def remote_hash(ssh: RamdiskSSH, remote: str, temporary: Path, name: str) -> str:
    local = temporary / name
    ssh.download(remote, local)
    h = hashlib.sha256()
    with local.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()
