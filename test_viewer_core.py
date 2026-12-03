"""Behavior checks for launch safety, private diagnostics, and saved profiles."""
import fcntl
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace

import viewer_core as core


class ViewerTests(unittest.TestCase):
    def setUp(self):
        # Unit tests must never dispatch to the developer's running desktop.
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(core, "run", return_value=None).start()
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.layout = core.Layout(self.root, self.root / "runtime/proton", self.root / "monitor-workspaces")
        self.layout.app.parent.mkdir(parents=True)
        self.layout.app.write_bytes(b"fixture viewer")
        self.layout.proton.parent.mkdir()
        self.layout.proton.write_text("fixture runtime")
        (self.layout.client_data / "Servers").mkdir(parents=True)
        (self.layout.client_data / "Logs").mkdir()
        (self.layout.prefix / "dosdevices").mkdir()
        (self.layout.prefix / "dosdevices/z:").symlink_to("/")
        self.profile = self.layout.client_data / "Servers/a computer with spaces.jump"
        self.profile.write_text(json.dumps({
            "TypeCode": 1, "UniqueId": "abc-123", "DisplayName": "Editing Mac",
            "MaxFrameRate": 60.0, "UseVirtualMonitors": True,
            "NumberOfVirtualMonitors": 1, "MatchScreenResolution": True,
            "Password": "DO-NOT-EXPORT", "NeuronId": "PRIVATE-ID",
        }))

    def tearDown(self):
        self.temp.cleanup()

    def test_profile_roundtrip_is_read_only_and_private(self):
        original = self.profile.read_bytes()
        rows = core.computers(self.layout)
        self.assertEqual(rows[0]["name"], "Editing Mac")
        self.assertNotIn("DO-NOT-EXPORT", repr(rows))
        self.assertNotIn("PRIVATE-ID", repr(rows))
        argument = core.profile_argument("abc-123", self.layout)
        self.assertTrue(argument.startswith("Z:\\"))
        self.assertIn("a computer with spaces.jump", argument)
        self.assertEqual(self.profile.read_bytes(), original)
        with self.assertRaises(ValueError):
            core.profile_argument("../../unrelated", self.layout)

    def test_malformed_and_noncomputer_profiles_are_skipped(self):
        (self.profile.parent / "broken.jump").write_text("{")
        (self.profile.parent / "ssh.jump").write_text('{"TypeCode": 2, "UniqueId": "ssh"}')
        self.assertEqual(len(core.computers(self.layout)), 1)

    def test_process_detection_is_scoped_to_exact_viewer(self):
        proc = self.root / "proc"
        proc.mkdir()
        for number, command in [(11, "Z:" + str(self.layout.app).replace("/", "\\")),
                                (12, "/another/prefix/JumpClient.exe"),
                                (13, "python3\0" + str(self.layout.app))]:
            (proc / str(number)).mkdir()
            (proc / str(number) / "cmdline").write_bytes(command.encode() + b"\0")
        self.assertEqual(core.client_pids(self.layout, proc), [11])

    def test_existing_viewer_is_focused_without_spawning(self):
        with mock.patch.object(core, "client_pids", return_value=[123]), \
             mock.patch.object(core, "focus_client", return_value=True) as focus, \
             mock.patch.object(core.subprocess, "Popen") as spawn:
            self.assertEqual(core.run_client(layout=self.layout), 0)
            focus.assert_called_once()
            spawn.assert_not_called()

    def test_startup_lock_prevents_duplicate_when_no_window_yet(self):
        with (self.root / "viewer.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with mock.patch.object(core, "client_pids", return_value=[]), \
                 mock.patch.object(core.subprocess, "Popen") as spawn:
                with self.assertRaisesRegex(ValueError, "still starting"):
                    core.run_client(layout=self.layout)
                spawn.assert_not_called()

    def test_connect_handoff_passes_one_unsplit_file_argument(self):
        with mock.patch.object(core, "client_pids", return_value=[123]), \
             mock.patch.object(core.subprocess, "Popen") as spawn:
            spawn.return_value.wait.return_value = 0
            core.run_client("abc-123", layout=self.layout)
            argv = spawn.call_args.args[0]
            self.assertEqual(argv[-1], core.profile_argument("abc-123", self.layout))
            self.assertEqual(len(argv), 5)
            self.assertEqual(spawn.call_args.kwargs["env"]["STEAM_COMPAT_DATA_PATH"], str(self.root / "proton-data"))

    def test_headless_launch_fails_without_starting_proton(self):
        with mock.patch.object(core, "client_pids", return_value=[]), \
             mock.patch.dict(os.environ, {}, clear=True), \
             mock.patch.object(core.subprocess, "Popen") as spawn:
            with self.assertRaisesRegex(ValueError, "No desktop display"):
                core.run_client(layout=self.layout)
            spawn.assert_not_called()

    def test_errors_are_returned_to_caller(self):
        with mock.patch.object(core, "client_pids", return_value=[]), \
             mock.patch.dict(os.environ, {"DISPLAY": ":0"}), \
             mock.patch.object(core, "ensure_layout_manager"), \
             mock.patch.object(core.subprocess, "Popen") as spawn:
            spawn.return_value.wait.return_value = 7
            spawn.return_value.poll.return_value = 7
            spawn.return_value.returncode = 7
            with self.assertRaisesRegex(ValueError, "code 7"):
                core.run_client(layout=self.layout)

    def test_report_never_exports_credentials_and_preserves_unknown_service_state(self):
        log = self.layout.client_data / "Logs/Viewer_2026_11_13.log"
        log.write_text("2026-11-13 nvdec not available\nsecret=DO-NOT-EXPORT\n")
        with mock.patch.object(core, "service_state", return_value={"load": "unknown", "active": "unknown"}), \
             mock.patch.object(core, "client_pids", return_value=[]), \
             mock.patch.object(core, "run", return_value=None):
            report = core.health(self.layout)
        self.assertEqual(report["incoming_jump_access"], "unknown")
        self.assertEqual(report["evidence"]["software_decode_date"], "2026-11-13")
        self.assertFalse(report["live_remote_playback_tested"])
        for private in ["DO-NOT-EXPORT", "PRIVATE-ID", "Editing Mac", "abc-123"]:
            self.assertNotIn(private, json.dumps(report))

    def test_preferences_are_atomic_private_and_validated(self):
        core.save_scale("1.75", self.layout)
        path = self.root / "viewer-preferences.json"
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(core.preferences(self.layout)["ui_scale"], "1.75")
        with self.assertRaises(ValueError):
            core.save_scale("20", self.layout)
        self.assertEqual(core.preferences(self.layout)["ui_scale"], "1.75")

    def test_interface_scale_keeps_preferred_physical_monitor(self):
        core.private_json(self.root / "viewer-preferences.json", {"session_monitor": "Primary display", "secondary_monitor": "Secondary display"})
        core.save_scale("1.25", self.layout)
        self.assertEqual(core.preferences(self.layout), {"ui_scale": "1.25", "session_monitor": "Primary display", "secondary_monitor": "Secondary display"})

    def monitor_reply(self, main_name="HDMI-A-3", main_id=1, main_on=True):
        return SimpleNamespace(returncode=0, stdout=json.dumps([
            {"id": 0, "name": "HDMI-A-2", "description": "Secondary display", "focused": True, "dpmsStatus": True},
            {"id": main_id, "name": main_name, "description": "Primary display", "focused": False, "dpmsStatus": main_on},
        ]))

    def test_preferred_monitor_uses_its_workspace_block_even_when_tv_has_focus(self):
        core.private_json(self.root / "viewer-preferences.json", {"session_monitor": "Primary display"})
        self.layout.workspace_state.write_text("0\tHDMI-A-2\tSecondary display\n1\tHDMI-A-3\tPrimary display\n")
        with mock.patch.object(core, "run", return_value=self.monitor_reply(main_id=8)):
            self.assertEqual(core.session_destination(self.layout), {"monitor": "HDMI-A-3", "workspace": "15"})

    def test_monitor_identity_survives_connector_and_workspace_assignment_changes(self):
        core.private_json(self.root / "viewer-preferences.json", {"session_monitor": "Primary display"})
        self.layout.workspace_state.write_text("0\tHDMI-A-2\tSecondary display\n3\tDP-4\tPrimary display\n")
        with mock.patch.object(core, "run", return_value=self.monitor_reply(main_name="DP-4", main_id=0)):
            self.assertEqual(core.session_destination(self.layout), {"monitor": "DP-4", "workspace": "35"})

    def test_asleep_or_missing_preferred_monitor_never_falls_back_to_tv(self):
        core.private_json(self.root / "viewer-preferences.json", {"session_monitor": "Primary display"})
        self.layout.workspace_state.write_text("0\tHDMI-A-2\tSecondary display\n1\tHDMI-A-3\tPrimary display\n")
        with mock.patch.object(core, "run", return_value=self.monitor_reply(main_on=False)):
            self.assertIsNone(core.session_destination(self.layout))
        self.layout.workspace_state.write_text("0\tHDMI-A-2\tSecondary display\n1\t\tPrimary display\n")
        with mock.patch.object(core, "run", return_value=self.monitor_reply()):
            self.assertIsNone(core.session_destination(self.layout))

    def test_stale_monitor_map_does_not_route_to_a_different_physical_display(self):
        core.private_json(self.root / "viewer-preferences.json", {"session_monitor": "Primary display"})
        self.layout.workspace_state.write_text("1\tHDMI-A-2\tPrimary display\n")
        with mock.patch.object(core, "run", return_value=self.monitor_reply()):
            self.assertIsNone(core.session_destination(self.layout))

    def test_default_target_uses_focused_monitors_block_without_guessing_when_map_missing(self):
        self.layout.workspace_state.write_text("4\tHDMI-A-2\tSecondary display\n")
        with mock.patch.object(core, "run", return_value=self.monitor_reply()):
            self.assertEqual(core.session_destination(self.layout), {"monitor": "HDMI-A-2", "workspace": "45"})
            self.layout.workspace_state.unlink()
            self.assertIsNone(core.session_destination(self.layout))

    def test_monitor_argument_rejects_dispatch_injection(self):
        with mock.patch.object(core, "run") as run:
            self.assertFalse(core.prepare_session_workspace({"monitor": 'HDMI-A-3"); bad()'}))
            run.assert_not_called()

    def test_session_layout_moves_remote_once_and_hides_only_computer_list(self):
        choices = [
            {"address": "0x11", "title": "Jump Desktop"},
            {"address": "0x12", "title": "Editing Mac"},
            {"address": "0x13", "title": "Client"},
        ]
        seen = set()
        with mock.patch.object(core, "windows", return_value=choices), \
             mock.patch.object(core, "session_destination", return_value={"monitor": "HDMI-A-3", "workspace": "15"}), \
             mock.patch.object(core, "prepare_session_workspace", return_value=True), \
             mock.patch.object(core, "move_window", return_value=True) as move, \
             mock.patch.object(core, "window_action", return_value=True):
            self.assertTrue(core.arrange_session(seen, self.layout))
            move.assert_has_calls([mock.call("0x11", "special:jump-controls"), mock.call("0x12", "15")])
            self.assertEqual(move.call_count, 2)
            choices[0]["workspace"] = {"name": "special:jump-controls"}
            core.arrange_session(seen, self.layout)
            self.assertEqual(move.call_count, 2)
        self.assertEqual(seen, {"0x11", "0x12"})

    def test_numbered_displays_are_sessions_but_unrelated_or_dialog_titles_are_not(self):
        saved = core.computers(self.layout)
        titles = ["Editing Mac", "Editing Mac - Display 1", "Editing Mac - Display 2",
                  "Editing Mac - Display 2 - Credentials", "Other Mac - Display 1",
                  "Editing Mac - Display 0", "Jump Desktop", "Client"]
        self.assertEqual([core.remote_display_number({"title": t}, saved) for t in titles],
                         [1, 1, 2, None, None, None, None, None])

    def test_secondary_target_never_falls_back_to_focused_main_screen(self):
        self.layout.workspace_state.write_text("0\tHDMI-A-2\tSecondary display\n1\tHDMI-A-3\tPrimary display\n")
        with mock.patch.object(core, "run", return_value=self.monitor_reply()):
            self.assertIsNone(core.session_destination(self.layout, 2))
            core.private_json(self.root / "viewer-preferences.json", {"secondary_monitor": "Secondary display"})
            self.assertEqual(core.session_destination(self.layout, 2), {"monitor": "HDMI-A-2", "workspace": "5"})
            core.private_json(self.root / "viewer-preferences.json", {"secondary_monitor": "Absent TV"})
            self.assertIsNone(core.session_destination(self.layout, 2))
            self.assertIsNone(core.session_destination(self.layout, 3))

    def test_dual_display_routes_separately_and_fullscreens_only_secondary(self):
        choices = [
            {"address": "0x11", "title": "Jump Desktop"},
            {"address": "0x12", "title": "Editing Mac - Display 1"},
            {"address": "0x13", "title": "Editing Mac - Display 2"},
        ]
        seen = set()
        def target(layout, display_number=1):
            return {"monitor": "HDMI-A-3", "workspace": "15"} if display_number == 1 else {"monitor": "HDMI-A-2", "workspace": "5"}
        with mock.patch.object(core, "windows", return_value=choices), \
             mock.patch.object(core, "session_destination", side_effect=target), \
             mock.patch.object(core, "prepare_session_workspace", return_value=True), \
             mock.patch.object(core, "tag_remote", return_value=True) as tag, \
             mock.patch.object(core, "move_window", return_value=True) as move, \
             mock.patch.object(core, "fullscreen_window", return_value=True) as fullscreen, \
             mock.patch.object(core, "window_action", return_value=True) as action:
            self.assertTrue(core.arrange_session(seen, self.layout))
            self.assertEqual(move.call_args_list, [mock.call("0x11", "special:jump-controls"),
                                                   mock.call("0x12", "15"), mock.call("0x13", "5")])
            fullscreen.assert_called_once_with("0x13")
            self.assertEqual(tag.call_args_list, [mock.call("0x12"), mock.call("0x13")])
            action.assert_called_once_with("focus", "0x12")
            choices[0]["workspace"] = {"name": "special:jump-controls"}
            choices[2]["workspace"] = {"name": "6"}  # Respect a later manual move.
            core.arrange_session(seen, self.layout)
            self.assertEqual(move.call_count, 3)
            self.assertEqual(fullscreen.call_count, 1)

    def test_numbered_session_keeps_computer_list_parked_when_screens_are_asleep(self):
        choices = [{"address": "0x11", "title": "Jump Desktop", "workspace": {"name": "special:jump-controls"}},
                   {"address": "0x12", "title": "Editing Mac - Display 1"},
                   {"address": "0x13", "title": "Editing Mac - Display 2"}]
        with mock.patch.object(core, "windows", return_value=choices), \
             mock.patch.object(core, "session_destination", return_value=None), \
             mock.patch.object(core, "move_window") as move:
            self.assertTrue(core.arrange_session(set(), self.layout))
            move.assert_not_called()

    def test_reconnecting_window_renamed_display_two_moves_to_tv_only_once(self):
        window = {"address": "0x12", "title": "Editing Mac"}
        seen, roles = set(), {}
        def target(layout, display_number=1):
            return {"monitor": "HDMI-A-3", "workspace": "15"} if display_number == 1 else {"monitor": "HDMI-A-2", "workspace": "5"}
        with mock.patch.object(core, "windows", return_value=[window]), \
             mock.patch.object(core, "session_destination", side_effect=target), \
             mock.patch.object(core, "prepare_session_workspace", return_value=True), \
             mock.patch.object(core, "tag_remote", return_value=True), \
             mock.patch.object(core, "move_window", return_value=True) as move, \
             mock.patch.object(core, "fullscreen_window", return_value=True) as fullscreen, \
             mock.patch.object(core, "window_action", return_value=True):
            core.arrange_session(seen, self.layout, roles)
            window["title"] = "Editing Mac - Display 2"
            core.arrange_session(seen, self.layout, roles)
            window["workspace"] = {"name": "6"}  # Subsequent user move stays respected.
            core.arrange_session(seen, self.layout, roles)
        self.assertEqual(move.call_args_list, [mock.call("0x12", "15"), mock.call("0x12", "5")])
        fullscreen.assert_called_once_with("0x12")
        self.assertEqual(roles, {"0x12": 2})

    def test_role_tracking_resets_on_disconnect_and_window_removal(self):
        window = {"address": "0x12", "title": "Editing Mac - Display 1"}
        seen, roles = {"0x12", "0x99"}, {"0x12": 1, "0x99": 2}
        with mock.patch.object(core, "windows", return_value=[window]) as windows, \
             mock.patch.object(core, "session_destination", return_value=None):
            core.arrange_session(seen, self.layout, roles)
            self.assertEqual(roles, {"0x12": 1})
            windows.return_value = []
            core.arrange_session(seen, self.layout, roles)
        self.assertEqual(roles, {})
        self.assertEqual(seen, set())

    def test_delayed_secondary_title_waits_for_tv_instead_of_marking_done(self):
        window = {"address": "0x12", "title": "Editing Mac - Display 2"}
        seen, roles = {"0x12"}, {"0x12": 1}
        with mock.patch.object(core, "windows", return_value=[window]), \
             mock.patch.object(core, "session_destination", return_value=None) as target, \
             mock.patch.object(core, "prepare_session_workspace", return_value=True), \
             mock.patch.object(core, "tag_remote", return_value=True), \
             mock.patch.object(core, "move_window", return_value=True) as move, \
             mock.patch.object(core, "fullscreen_window", return_value=True), \
             mock.patch.object(core, "window_action", return_value=True):
            core.arrange_session(seen, self.layout, roles)
            self.assertEqual(seen, set())
            move.assert_not_called()
            target.return_value = {"monitor": "HDMI-A-2", "workspace": "5"}
            core.arrange_session(seen, self.layout, roles)
            move.assert_called_once_with("0x12", "5")
            self.assertEqual(seen, {"0x12"})

    def test_return_to_viewer_prefers_primary_over_recent_secondary(self):
        choices = [{"address": "0x11", "title": "Editing Mac - Display 1", "focusHistoryID": 4},
                   {"address": "0x12", "title": "Editing Mac - Display 2", "focusHistoryID": 0}]
        with mock.patch.object(core, "windows", return_value=choices), \
             mock.patch.object(core, "window_action", return_value=True) as action:
            self.assertTrue(core.focus_client(self.layout))
            action.assert_called_once_with("focus", "0x11")

    def test_failed_secondary_fullscreen_retries_without_rearranging_primary(self):
        choices = [{"address": "0x12", "title": "Editing Mac - Display 1"},
                   {"address": "0x13", "title": "Editing Mac - Display 2"}]
        seen = {"0x12"}
        with mock.patch.object(core, "windows", return_value=choices), \
             mock.patch.object(core, "session_destination", return_value={"monitor": "HDMI-A-2", "workspace": "5"}), \
             mock.patch.object(core, "prepare_session_workspace", return_value=True), \
             mock.patch.object(core, "tag_remote", return_value=True), \
             mock.patch.object(core, "move_window", return_value=True) as move, \
             mock.patch.object(core, "fullscreen_window", side_effect=[False, True]), \
             mock.patch.object(core, "window_action", return_value=True):
            core.arrange_session(seen, self.layout)
            self.assertEqual(seen, {"0x12"})
            core.arrange_session(seen, self.layout)
            self.assertEqual(seen, {"0x12", "0x13"})
            self.assertEqual(move.call_args_list, [mock.call("0x13", "5"), mock.call("0x13", "5")])

    def test_new_session_waits_for_main_monitor_and_retries_after_wake(self):
        session = {"address": "0x12", "title": "Editing Mac"}
        seen = set()
        with mock.patch.object(core, "windows", return_value=[session]), \
             mock.patch.object(core, "session_destination", side_effect=[None, {"monitor": "HDMI-A-3", "workspace": "15"}]), \
             mock.patch.object(core, "prepare_session_workspace", return_value=True) as prepare, \
             mock.patch.object(core, "move_window", return_value=True) as move, \
             mock.patch.object(core, "window_action", return_value=True):
            core.arrange_session(seen, self.layout)
            self.assertEqual(seen, set())
            move.assert_not_called()
            prepare.assert_not_called()
            core.arrange_session(seen, self.layout)
            move.assert_called_once_with("0x12", "15")
            self.assertEqual(seen, {"0x12"})

    def test_failed_workspace_preparation_does_not_move_or_mark_session_done(self):
        session = {"address": "0x12", "title": "Editing Mac"}
        seen = set()
        with mock.patch.object(core, "windows", return_value=[session]), \
             mock.patch.object(core, "session_destination", return_value={"monitor": "HDMI-A-3", "workspace": "15"}), \
             mock.patch.object(core, "prepare_session_workspace", return_value=False), \
             mock.patch.object(core, "move_window") as move:
            core.arrange_session(seen, self.layout)
            move.assert_not_called()
            self.assertEqual(seen, set())

    def test_workspace_arguments_reject_lua_injection(self):
        with mock.patch.object(core, "run") as run:
            self.assertFalse(core.move_window('0x11"', "5"))
            self.assertFalse(core.move_window("0x11", '5" } )'))
            run.assert_not_called()

    def test_disconnect_restores_only_the_parked_computer_list_without_stealing_focus(self):
        choices = [
            {"address": "0x11", "title": "Jump Desktop", "workspace": {"id": -98, "name": "special:jump-controls"}},
            {"address": "0x12", "title": "Client", "workspace": {"id": -98, "name": "special:jump-controls"}},
            {"address": "0x13", "title": "Settings", "workspace": {"id": 12, "name": "12"}},
        ]
        seen = {"0x11", "0x12", "0x99"}
        with mock.patch.object(core, "windows", return_value=choices), \
             mock.patch.object(core, "run", return_value=SimpleNamespace(returncode=0, stdout='{"id":12}')), \
             mock.patch.object(core, "move_window", return_value=True) as move, \
             mock.patch.object(core, "window_action") as action:
            self.assertFalse(core.arrange_session(seen, self.layout))
        move.assert_called_once_with("0x11", "12")
        action.assert_not_called()
        self.assertEqual(seen, set())

    def test_disconnected_control_recovery_retries_failed_moves_and_then_leaves_window_alone(self):
        control = {"address": "0x11", "title": "Jump Desktop", "workspace": {"id": -98, "name": "special:jump-controls"}}
        with mock.patch.object(core, "windows", return_value=[control]), \
             mock.patch.object(core, "run", return_value=SimpleNamespace(returncode=0, stdout='{"id":12}')), \
             mock.patch.object(core, "move_window", side_effect=[False, True]) as move:
            seen = set()
            core.arrange_session(seen, self.layout)
            core.arrange_session(seen, self.layout)
            control["workspace"] = {"id": 12, "name": "12"}
            core.arrange_session(seen, self.layout)
        self.assertEqual(move.call_args_list, [mock.call("0x11", "12"), mock.call("0x11", "12")])

    def test_disconnected_controls_are_not_moved_when_desktop_state_is_unavailable(self):
        control = {"address": "0x11", "title": "Jump Desktop", "workspace": {"id": -98, "name": "special:jump-controls"}}
        with mock.patch.object(core, "windows", return_value=[control]), \
             mock.patch.object(core, "run", return_value=None), \
             mock.patch.object(core, "move_window") as move:
            self.assertFalse(core.arrange_session(set(), self.layout))
        move.assert_not_called()

    def test_focus_does_not_report_success_when_parked_window_cannot_be_revealed(self):
        control = {"address": "0x11", "title": "Jump Desktop", "workspace": {"id": -98, "name": "special:jump-controls"}}
        with mock.patch.object(core, "windows", return_value=[control]), \
             mock.patch.object(core, "run", return_value=SimpleNamespace(returncode=0, stdout='{"id":12}')), \
             mock.patch.object(core, "move_window", return_value=False), \
             mock.patch.object(core, "window_action", return_value=True) as action:
            self.assertFalse(core.focus_client(self.layout))
        action.assert_not_called()

    def test_recovery_uses_underlying_regular_workspace_when_special_workspace_is_active(self):
        replies = [SimpleNamespace(returncode=0, stdout='{"id":-98}'),
                   SimpleNamespace(returncode=0, stdout='[{"focused":false,"activeWorkspace":{"id":2}},'
                                                       '{"focused":true,"activeWorkspace":{"id":11}}]')]
        with mock.patch.object(core, "run", side_effect=replies):
            self.assertEqual(core.active_normal_workspace(), "11")

    def test_health_distinguishes_intentionally_parked_controls_from_stranded_controls(self):
        control = {"address": "0x11", "title": "Jump Desktop", "workspace": {"id": -98, "name": "special:jump-controls"}}
        session = {"address": "0x12", "title": "Editing Mac", "workspace": {"id": 15, "name": "15"}}
        with mock.patch.object(core, "service_state", return_value={"load": "masked", "active": "inactive"}), \
             mock.patch.object(core, "client_pids", return_value=[99]), \
             mock.patch.object(core, "run", return_value=None), \
             mock.patch.object(core, "windows", return_value=[control]) as windows:
            disconnected = core.health(self.layout)
            self.assertEqual(disconnected["window_layout"]["stranded_computer_lists"], 1)
            row = next(row for row in core.health_rows(disconnected) if row[0] == "Window access")
            self.assertEqual(row[2], "note")
            windows.return_value = [control, session]
            connected = core.health(self.layout)
            self.assertEqual(connected["window_layout"]["stranded_computer_lists"], 0)
            self.assertEqual(connected["window_layout"]["remote_session_workspaces"], [15])
            self.assertEqual(connected["window_layout"]["auxiliary_windows_with_remote_session"], 0)

    def test_large_client_surface_is_hidden_but_small_login_dialog_is_not(self):
        parent = {"address": "0x11", "title": "Editing Mac", "pid": 99, "size": [1200, 800]}
        overlay = {"address": "0x12", "title": "Client", "pid": 99, "xwayland": True, "size": [1200, 780]}
        small = {**overlay, "address": "0x13", "size": [500, 350]}
        self.assertTrue(core.is_large_client_surface(overlay, [parent]))
        self.assertFalse(core.is_large_client_surface(small, [parent]))
        self.assertFalse(core.is_large_client_surface({**overlay, "pid": 100}, [parent]))
        with mock.patch.object(core, "windows", return_value=[parent, overlay, small]), \
             mock.patch.object(core, "session_destination", return_value={"monitor": "HDMI-A-3", "workspace": "15"}), \
             mock.patch.object(core, "prepare_session_workspace", return_value=True), \
             mock.patch.object(core, "move_window", return_value=True) as move, \
             mock.patch.object(core, "detach_client_surface", return_value=True), \
             mock.patch.object(core, "window_action", return_value=True):
            core.arrange_session(set(), self.layout)
        self.assertEqual(move.call_args_list, [mock.call("0x11", "15"), mock.call("0x12", "special:jump-controls")])

    def test_return_to_viewer_selects_remote_not_recent_client_overlay(self):
        choices = [
            {"address": "0x11", "title": "Editing Mac", "focusHistoryID": 5},
            {"address": "0x12", "title": "Client", "focusHistoryID": 0},
        ]
        with mock.patch.object(core, "windows", return_value=choices), \
             mock.patch.object(core, "window_action", return_value=True) as action:
            self.assertTrue(core.focus_client(self.layout))
        action.assert_called_once_with("focus", "0x11")

    def test_detaching_helper_leaves_same_named_small_dialog_alone(self):
        parent = {"address": "0x11", "title": "Editing Mac", "pid": 99, "size": [1200, 800]}
        overlay = {"address": "0x12", "title": "Client", "pid": 99, "xwayland": True, "size": [1200, 780]}
        props = ('_NET_WM_PID(CARDINAL) = 99\nWM_NAME(STRING) = "Client"\n'
                 '_NET_WM_WINDOW_TYPE(ATOM) = _NET_WM_WINDOW_TYPE_DIALOG\n'
                 'WM_TRANSIENT_FOR(WINDOW): window id # 0x11\n')
        def response(argv, **_):
            if '-root' in argv:
                text = '_NET_CLIENT_LIST(WINDOW): window id # 0x13, 0x12'
            elif argv[2] == '0x11':
                text = '_NET_WM_PID(CARDINAL) = 99\nWM_NAME(STRING) = "Editing Mac"\n'
            else:
                text = props
            return SimpleNamespace(returncode=0, stdout=text)
        sizes = {'0x11': (1920, 1280), '0x12': (1920, 1250), '0x13': (600, 400)}
        with mock.patch.object(core, 'run', side_effect=response) as run, \
             mock.patch.object(core, 'x11_window_size', side_effect=sizes.get):
            self.assertTrue(core.detach_client_surface(overlay, [parent]))
        removals = [c.args[0] for c in run.call_args_list if '-remove' in c.args[0]]
        self.assertEqual(removals, [['xprop', '-id', '0x12', '-remove', 'WM_TRANSIENT_FOR']])


if __name__ == "__main__":
    unittest.main()
