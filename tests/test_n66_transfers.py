"""Legacy SCP must preserve a complete remote resource filename."""

import shlex
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from n66_install_radio_patch import RamdiskSSH


class TransferTests(unittest.TestCase):
    def test_remote_paths_survive_remote_shell_parsing(self):
        ssh = object.__new__(RamdiskSSH)
        ssh.sshpass = "/tool/sshpass"
        ssh.port = 2224
        ssh.options = []
        ssh.env = {}
        remote = "/mnt8/Wallpaper/Head Mask 'quoted'.HEIC"
        with patch("n66_install_radio_patch.subprocess.run",
                   return_value=types.SimpleNamespace(returncode=0)) as run:
            ssh.upload(Path("/local/Head Mask.HEIC"), remote)
            uploaded = run.call_args.args[0][-1].split(":", 1)[1]
            self.assertEqual(shlex.split(uploaded), [remote])
            ssh.download(remote, Path("/local/downloaded image"))
            args = run.call_args.args[0]
            self.assertIn("-T", args)
            self.assertEqual(shlex.split(args[-2].split(":", 1)[1]), [remote])


if __name__ == "__main__":
    unittest.main()
