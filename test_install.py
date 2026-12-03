"""Fresh-install, path portability, conflict handling, and data preservation."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import install
import viewer_core as core


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="jump viewer ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.locations = install.Locations(self.root / "share/launcher's $100% app",
                                           self.root / "bin/jump-viewer",
                                           self.root / "share/applications/jump-viewer.desktop")
        self.runtime = self.root / "private/runtime"
        self.layout = core.Layout(self.runtime, self.root / "proton", self.root / "monitor-map")

    def test_fresh_install_entrypoint_and_uninstall_keep_runtime(self):
        install.install(self.locations)
        env = dict(os.environ, JUMP_VIEWER_HOME=str(self.runtime), XDG_DATA_HOME=str(self.root / "share"))
        result = subprocess.run([str(self.locations.command), "--help"], env=env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("health", result.stdout)
        # Config, a saved profile, and payload are deliberately outside app files.
        self.runtime.mkdir(parents=True)
        profile = self.runtime / "keep.jump"
        profile.write_text("private fixture")
        self.assertEqual(install.uninstall(self.locations), [])
        self.assertEqual(profile.read_text(), "private fixture")
        self.assertFalse(self.locations.app.exists())
        self.assertFalse(self.locations.command.exists())
        self.assertFalse(self.locations.desktop.exists())

    def test_desktop_file_with_shell_characters_validates(self):
        if not shutil.which("desktop-file-validate"):
            self.skipTest("desktop-file-validate is not installed")
        install.install(self.locations)
        result = subprocess.run(["desktop-file-validate", str(self.locations.desktop)], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("100%%", self.locations.desktop.read_text())

    def test_refuses_unrelated_launcher_before_any_app_writes(self):
        self.locations.command.parent.mkdir(parents=True)
        self.locations.command.write_text("my unrelated launcher")
        with self.assertRaisesRegex(ValueError, "unrelated file"):
            install.install(self.locations)
        self.assertFalse(self.locations.app.exists())
        self.assertEqual(self.locations.command.read_text(), "my unrelated launcher")

    def test_refuses_unmanaged_app_directory(self):
        self.locations.app.mkdir(parents=True)
        (self.locations.app / install.MARKER).write_text("[]")
        with self.assertRaisesRegex(ValueError, "unmanaged"):
            install.install(self.locations)
        self.assertFalse(self.locations.command.exists())

    def test_reinstall_and_uninstall_preserve_edited_and_unknown_files(self):
        install.install(self.locations)
        install.install(self.locations)
        self.locations.command.write_text("my modified launcher")
        extra = self.locations.app / "my-notes.txt"
        extra.write_text("keep me")
        kept = install.uninstall(self.locations)
        self.assertIn(str(self.locations.command), kept)
        self.assertEqual(extra.read_text(), "keep me")
        self.assertEqual(self.locations.command.read_text(), "my modified launcher")

    def test_symlink_destination_is_never_overwritten(self):
        target = self.root / "valuable"
        target.write_text("keep")
        self.locations.command.parent.mkdir(parents=True)
        self.locations.command.symlink_to(target)
        with self.assertRaises(ValueError):
            install.install(self.locations)
        self.assertEqual(target.read_text(), "keep")

    def test_config_paths_are_private_and_survive_scale_changes(self):
        client = self.root / "own viewer/JumpClient.exe"
        client.parent.mkdir()
        client.write_bytes(b"fixture")
        proton = self.root / "custom Proton/proton"
        proton.parent.mkdir()
        proton.write_text("fixture")
        steam = self.root / "custom Steam"
        steam.mkdir()
        args = SimpleNamespace(client=str(client), proton=str(proton), steam=str(steam),
                               primary_monitor="Display A", secondary_monitor="Display B", scale="1.25")
        path = install.configure(args, self.layout)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        core.save_scale("2", self.layout)
        with mock.patch.dict(os.environ, {"JUMP_VIEWER_PROTON": ""}):
            configured = core.Layout(self.runtime)
        self.assertEqual(configured.app, client)
        self.assertEqual(configured.proton, proton)
        env = core.make_environment(configured)
        self.assertEqual(env["STEAM_COMPAT_CLIENT_INSTALL_PATH"], str(steam))
        self.assertEqual(env["STEAM_COMPAT_DATA_PATH"], str(self.runtime / "proton-data"))
        self.assertEqual(core.preferences(configured)["secondary_monitor"], "Display B")
        install.configure(SimpleNamespace(clear_secondary=True), self.layout)
        self.assertNotIn("secondary_monitor", core.preferences(self.layout))

    def test_invalid_configuration_does_not_replace_previous_settings(self):
        path = install.configure(SimpleNamespace(primary_monitor="Display A"), self.layout)
        original = path.read_bytes()
        with self.assertRaises(ValueError):
            install.configure(SimpleNamespace(client=str(self.root / "missing.exe")), self.layout)
        self.assertEqual(path.read_bytes(), original)

    def test_health_on_a_fresh_install_never_launches_proton(self):
        install.install(self.locations)
        env = dict(os.environ, JUMP_VIEWER_HOME=str(self.runtime),
                   JUMP_VIEWER_PROTON=str(self.root / "missing/proton"),
                   XDG_DATA_HOME=str(self.root / "share"))
        result = subprocess.run(["/usr/bin/python3", str(self.locations.app / "viewer.py"), "health", "--save"],
                                env=env, text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertFalse(report["viewer_present"])
        self.assertFalse(report["runtime_present"])
        self.assertFalse(report["prefix_present"])
        self.assertEqual(report["saved_computers"], [])
        self.assertFalse(report["live_remote_playback_tested"])
        self.assertEqual((self.runtime / "reports/latest-health.json").stat().st_mode & 0o777, 0o600)
        self.assertFalse((self.runtime / "proton-data").exists())

    def test_manager_inherits_the_selected_runtime_without_touching_source(self):
        with mock.patch.object(core.subprocess, "Popen") as spawn:
            core.ensure_layout_manager(self.layout)
        env = spawn.call_args.kwargs["env"]
        self.assertEqual(env["JUMP_VIEWER_HOME"], str(self.runtime))
        self.assertEqual(env["JUMP_VIEWER_PROTON"], str(self.layout.proton))
        self.assertTrue((self.runtime / "window-layout.log").is_file())

    def test_first_launch_creates_compat_directory_before_proton_takes_its_lock(self):
        self.layout.app.parent.mkdir(parents=True)
        self.layout.app.write_bytes(b"fixture")
        self.layout.proton.write_text("fixture")

        def spawn(*args, **kwargs):
            compat = Path(kwargs["env"]["STEAM_COMPAT_DATA_PATH"])
            self.assertTrue(compat.is_dir())
            self.assertEqual(compat.stat().st_mode & 0o777, 0o700)
            self.assertFalse((compat / "pfx").exists())
            return SimpleNamespace(wait=lambda: 0)

        with mock.patch.dict(os.environ, {"DISPLAY": ":test"}), \
             mock.patch.object(core, "client_pids", return_value=[]), \
             mock.patch.object(core, "ensure_layout_manager"), \
             mock.patch.object(core.subprocess, "Popen", side_effect=spawn):
            self.assertEqual(core.run_client(layout=self.layout), 0)

    def test_malformed_settings_and_relative_paths_are_ignored(self):
        core.private_json(self.runtime / "viewer-preferences.json", {
            "ui_scale": [], "client_path": "relative/client.exe", "proton_path": 7,
            "session_monitor": "bad\nidentity", "Password": "never-keep",
        })
        self.assertEqual(core.preferences(self.layout), {"ui_scale": "1.5"})


if __name__ == "__main__":
    unittest.main()
