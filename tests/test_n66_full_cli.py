"""Safety checks for the N66AP interactive firmware workflow."""

from __future__ import annotations

import hashlib
import io
import json
import plistlib
import sys
import tempfile
import types
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from n66_extract_os import extract  # noqa: E402
from n66_full_cli import Flow, ask_yes_no, choose_firmware_source, main  # noqa: E402


class FirmwareExtractionTests(unittest.TestCase):
    def test_selects_one_board_and_rechecks_extracted_image(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            ipsw = root / "source.ipsw"
            payload = b"verified-test-image" * 31
            manifest = {"ProductBuildVersion": "20H392", "BuildIdentities": [
                {"Info": {"DeviceClass": "d21ap"},
                 "Manifest": {"OS": {"Info": {"Path": "Firmware/os.dmg"}}}},
                {"Info": {"DeviceClass": "d20ap"},
                 "Manifest": {"OS": {"Info": {"Path": "Firmware/other.dmg"}}}},
            ]}
            with zipfile.ZipFile(ipsw, "w") as zf:
                zf.writestr("BuildManifest.plist", plistlib.dumps(manifest))
                zf.writestr("Firmware/os.dmg", payload)
                zf.writestr("Firmware/other.dmg", b"other board")
            source_hash = hashlib.sha1(ipsw.read_bytes()).hexdigest()
            path = extract(ipsw, root / "images", "d21ap", "20H392", source_hash)
            self.assertEqual(path.read_bytes(), payload)
            self.assertEqual(extract(ipsw, root / "images", "d21ap", "20H392", source_hash), path)
            path.write_bytes(b"changed" + payload)
            with self.assertRaises(ValueError):
                extract(ipsw, root / "images", "d21ap", "20H392", source_hash)
            with self.assertRaises(ValueError):
                extract(ipsw, root / "other", "n66ap", "20H392", source_hash)


class PromptTests(unittest.TestCase):
    def test_ecid_leading_zeros_are_same_phone_but_other_ecid_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            flow = object.__new__(Flow)
            flow.workspace = root
            flow.status_file = root / "n66ap-flow.json"
            flow.status = {"schema": 1, "target": "n66ap-20H392",
                           "device_ecid": "0x000002768cbd52ec", "steps": {}}
            flow.status_file.write_text(json.dumps(flow.status))
            flow.status["device_ecid"] = "0x2768cbd52ec"
            flow.save("capture")
            saved = json.loads(flow.status_file.read_text())
            self.assertEqual(saved["device_ecid"], "0x2768cbd52ec")
            flow.status["device_ecid"] = "0x1234"
            with self.assertRaisesRegex(RuntimeError, "identity changed"):
                flow.save("capture")
            self.assertEqual(json.loads(flow.status_file.read_text()), saved)

    def test_parallel_progress_updates_preserve_other_steps(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            flow = object.__new__(Flow)
            flow.workspace = root
            flow.status_file = root / "n66ap-flow.json"
            flow.status = {"schema": 1, "target": "n66ap-20H392",
                           "device_ecid": "0x1", "steps": {"adopt": "earlier"}}
            flow.status_file.write_text(json.dumps({
                "schema": 1, "target": "n66ap-20H392",
                "steps": {"prepare": "from another process"}}))
            flow.save("boot")
            persisted = json.loads(flow.status_file.read_text())
            self.assertEqual(set(persisted["steps"]), {"prepare", "adopt", "boot"})
            self.assertEqual(persisted["device_ecid"], "0x1")

    def test_adopt_rejects_a_bundle_for_another_phone(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            source = root / "existing"
            source.mkdir()
            flow = object.__new__(Flow)
            flow.existing_bundle = source
            flow.artifacts = root / "artifacts"
            flow.artifacts.mkdir()
            flow.status = {"schema": 1, "target": "n66ap-20H392",
                           "device_ecid": "0x1", "steps": {}}
            with patch("n66_boot_installed.check_import", return_value={"ecid": "0x2"}), \
                    patch("n66_boot_installed.import_bundle") as importer:
                with self.assertRaisesRegex(RuntimeError, "different phone"):
                    flow.adopt()
                importer.assert_not_called()

    def test_menu_opens_without_creating_a_workspace(self) -> None:
        with patch.object(sys, "argv", ["n66ap.sh"]), patch("builtins.input", return_value="5"), \
                patch("n66_full_cli.workspace_path", side_effect=AssertionError("workspace opened")), \
                redirect_stdout(io.StringIO()):
            main()

    def test_confirmation_requires_explicit_y_or_n(self) -> None:
        with patch("builtins.input", side_effect=["", "yes", "Y"]):
            self.assertTrue(ask_yes_no("Proceed?"))
        with patch("builtins.input", return_value="N"):
            self.assertFalse(ask_yes_no("Proceed?"))
        with patch("builtins.input", side_effect=EOFError):
            with self.assertRaises(RuntimeError):
                ask_yes_no("Proceed?")

    def test_only_volume_deletion_asks_y_or_n(self) -> None:
        package = types.ModuleType("plusra1n")
        package.__path__ = []  # type: ignore[attr-defined]
        confirm = types.ModuleType("plusra1n.confirm")
        cli = types.ModuleType("plusra1n.cli")
        sshrd = types.ModuleType("plusra1n.sshrd")
        sshrd.attached = lambda *_args, **_kwargs: None  # type: ignore[attr-defined]
        seen: list[str] = []

        def confirm_preconditions(ask=input):  # noqa: A002
            return ask("Type exactly 'I ACCEPT' to continue: ")

        def confirm_action(message, token, ask=input):  # noqa: A002
            seen.append(ask(f"Type '{token}' to proceed: "))

        def main(argv):
            confirm_action("Boot", "BOOT IOS16 RAMDISK")
            confirm_action("Delete disk1s8", "DELETE disk1s8")
            return 0

        confirm.confirm_preconditions = confirm_preconditions  # type: ignore[attr-defined]
        confirm.confirm_action = confirm_action  # type: ignore[attr-defined]
        confirm.require_confirmed = lambda _project: None  # type: ignore[attr-defined]
        cli.main = main  # type: ignore[attr-defined]
        package.confirm = confirm  # type: ignore[attr-defined]
        package.sshrd = sshrd  # type: ignore[attr-defined]
        prompts: list[str] = []

        def answer(prompt: str = "") -> str:
            prompts.append(prompt)
            return "Y"

        flow = object.__new__(Flow)
        flow.engine = Path("/nonexistent-test-engine")
        flow.ensure_engine = lambda: None  # type: ignore[method-assign]
        with patch.dict(sys.modules, {"plusra1n": package, "plusra1n.confirm": confirm,
                                      "plusra1n.cli": cli, "plusra1n.sshrd": sshrd}), patch("builtins.input", answer):
            flow.engine_command("boot", "ios16-sshrd")
        self.assertEqual(seen, ["BOOT IOS16 RAMDISK", "DELETE disk1s8"])
        self.assertEqual(prompts, ["Erase the displayed phone volume(s)? [Y/N]: "])

    def test_existing_firmware_can_be_selected_by_number(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            args = types.SimpleNamespace(firmware_dir=None)
            with patch("builtins.input", side_effect=["1", folder]):
                choose_firmware_source(args)
            self.assertEqual(args.firmware_dir, Path(folder).resolve())

    def test_capture_reuses_completed_stock_ramdisk(self) -> None:
        flow = object.__new__(Flow)
        flow.prepare = lambda: None  # type: ignore[method-assign]
        flow.expected_ecid = lambda: 0x1  # type: ignore[method-assign]
        commands = []
        flow.engine_command = lambda *args: commands.append(args)  # type: ignore[method-assign]
        flow.engine_stage = lambda name: ({} if name == "prepare-stock-sshrd" else
                                          (_ for _ in ()).throw(RuntimeError("missing")))  # type: ignore[method-assign]
        flow.require_dfu = lambda **_kwargs: (_ for _ in ()).throw(KeyboardInterrupt)  # type: ignore[method-assign]
        with self.assertRaises(KeyboardInterrupt), redirect_stdout(io.StringIO()):
            flow.capture()
        self.assertIn(("boot-stock-sshrd", "--plan"), commands)
        self.assertNotIn(("prepare-stock-sshrd",), commands)

    def test_new_install_preserves_old_adopted_boot_and_shared_firmware(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            flow = object.__new__(Flow)
            flow.workspace = root
            flow.engine = root / "engine"
            flow.firmware_dir = None
            flow.artifacts = root / "artifacts"
            (flow.artifacts / "boot").mkdir(parents=True)
            (flow.artifacts / "boot/image").write_bytes(b"old phone")
            (flow.artifacts / "firmware").mkdir()
            flow.status_file = root / "n66ap-flow.json"
            flow.status = {"schema": 1, "target": "n66ap-20H392", "device_ecid": "0x1",
                           "steps": {"prepare": "prepared", "adopt": "adopted", "boot": "booted"}}
            flow.status_file.write_text(json.dumps(flow.status))
            self.assertTrue(flow.separate_adopted_phone("0x2"))
            self.assertEqual(flow.expected_ecid(), 2)
            self.assertFalse(flow.done("adopt"))
            self.assertTrue(flow.done("prepare"))
            self.assertTrue((flow.artifacts / "firmware").is_dir())
            self.assertFalse((flow.artifacts / "boot").exists())
            saved = list((root / "saved-phones").glob("*/boot/image"))
            self.assertEqual(saved[0].read_bytes(), b"old phone")
            flow.status["steps"]["capture"] = "captured"
            self.assertFalse(flow.separate_adopted_phone("0x3"))


if __name__ == "__main__":
    unittest.main()
