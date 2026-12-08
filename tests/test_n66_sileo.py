"""Exercise Sileo setup without changing a phone during tests."""

from contextlib import nullcontext
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from n66_configure_sileo import configure


class SileoSetupTests(unittest.TestCase):
    def run_setup(self, statuses, *, bootstrap=True):
        commands = []
        status = iter(statuses)

        def command(cmd, **_kwargs):
            commands.append(cmd)
            if cmd == "/sbin/mount":
                return "/dev/disk1s8 on / (apfs, local, read-only)"
            if cmd.startswith("/usr/sbin/ioreg"):
                return '"unique-chip-id" = <0100000000000000>'
            if cmd.startswith("test -x"):
                return "ready" if bootstrap else ""
            if cmd.startswith("/var/jb/usr/bin/dpkg-query"):
                return next(status)
            return ""

        with patch("n66_configure_sileo.usb_forward", return_value=nullcontext()), patch(
            "n66_configure_sileo.RamdiskSSH"
        ) as ssh_type:
            ssh_type.return_value.command.side_effect = command
            if bootstrap:
                configure("test-phone", Path("/tool/sshpass"), 1)
            else:
                with self.assertRaisesRegex(RuntimeError, "Procursus bootstrap"):
                    configure("test-phone", Path("/tool/sshpass"), 1)
        return commands

    def test_holds_existing_sileo_files_in_place(self):
        commands = self.run_setup(["install ok installed"] * 2)
        self.assertFalse(any(" update" in cmd or " install org.coolstar.sileo" in cmd
                             for cmd in commands))
        self.assertTrue(any(cmd.endswith("apt-get check") for cmd in commands))

    def test_installs_only_after_checking_the_existing_bootstrap(self):
        commands = self.run_setup(["", "install ok installed"])
        update = next(i for i, cmd in enumerate(commands) if cmd.endswith(" update"))
        install = next(i for i, cmd in enumerate(commands) if cmd.endswith(" install org.coolstar.sileo"))
        self.assertLess(update, install)
        self.assertIn("AllowUnauthenticated=false", commands[install])
        self.assertTrue(commands[-1].endswith("apt-get check"))
        self.assertFalse(any(cmd.startswith("export PATH=")
                             for cmd in self.run_setup([], bootstrap=False)))


if __name__ == "__main__":
    unittest.main()
