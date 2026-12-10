"""Exercise the macOS branch with synthetic audio and no desktop side effects."""
from array import array
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shlex
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import desktop_macos
import launcher


class MacDesktopTests(unittest.TestCase):
    def test_plan_and_session_url(self):
        actions, terminal = desktop_macos.workspace_plan({
            "work_chats": ["https://chatgpt.com/local/00000000-0000-4000-8000-000000000001"],
            "profiles": ["https://github.com/example"],
            "spotify_playlist": "https://open.spotify.com/playlist/Example",
            "dot_url": "https://chatgpt.com/dots/example",
            "macos_output_volume": 40,
            "macos_resume_terminal": True,
        })
        self.assertTrue(terminal)
        self.assertEqual(actions[0].argv, (desktop_macos.OSASCRIPT, "-e", "set volume output volume 40"))
        self.assertEqual(actions[1].argv, (desktop_macos.OPEN, "-a", "Claude"))
        self.assertEqual(actions[2].argv, (desktop_macos.OPEN, "codex://threads/00000000-0000-4000-8000-000000000001"))
        for action in actions[3:]:
            self.assertEqual(action.argv[:3], (desktop_macos.OPEN, "-a", "Google Chrome"))

    def test_rejects_untyped_values_and_invalid_local_thread(self):
        for config in (
            {"macos_resume_terminal": "false"},
            {"macos_output_volume": True},
            {"macos_output_volume": 101},
            {"work_chats": ["https://chatgpt.com/local/new"]},
            {"macos_browser_app": ""},
            {"macos_browser_app": "Firefox\nopen -a Evil"},
            {"macos_terminal_session_limit": 0},
            {"macos_terminal_session_limit": 11},
            {"macos_terminal_session_limit": True},
            {"macos_cli_sessions": ["not-a-uuid"]},
            {"macos_cli_sessions": ["00000000-0000-4000-8000-000000000001"] * 2},
        ):
            with self.subTest(config=config), self.assertRaises(ValueError):
                desktop_macos.workspace_plan(config)

    def test_terminal_session_limit_is_used_for_discovery(self):
        config = {"open_claude_desktop": False, "open_dot": False,
                  "macos_resume_terminal": True, "macos_terminal_session_limit": 5}
        with (patch.object(desktop_macos, "workspace_settings", return_value=config),
              patch.object(desktop_macos, "require_unlocked"),
              patch.object(desktop_macos.shutil, "which", return_value="/usr/bin/claude"),
              patch.object(desktop_macos, "recent_claude_sessions", return_value=[]) as recent,
              redirect_stdout(StringIO())):
            desktop_macos.restore_workspace(True)
        self.assertEqual(recent.call_args.kwargs, {"limit": 5, "entrypoint": "cli", "include": []})

    def test_selected_cli_sessions_keep_configured_order(self):
        ids = ["00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002"]
        config = {"open_claude_desktop": False, "open_dot": False,
                  "macos_resume_terminal": True, "macos_cli_sessions": ids}
        sessions = [(ids[1], Path.cwd()), (ids[0], Path.cwd())]
        with (patch.object(desktop_macos, "workspace_settings", return_value=config),
              patch.object(desktop_macos, "require_unlocked"),
              patch.object(desktop_macos.shutil, "which", return_value="/usr/bin/claude"),
              patch.object(desktop_macos, "recent_claude_sessions", return_value=sessions) as recent,
              patch.object(desktop_macos, "run_action") as opened,
              redirect_stdout(StringIO())):
            desktop_macos.restore_workspace(True)
        self.assertEqual(recent.call_args.kwargs, {"limit": 2, "entrypoint": "cli", "include": ids})
        self.assertEqual(len(opened.call_args_list), 2)
        for index, ident in enumerate(ids):
            self.assertIn(ident, opened.call_args_list[index].args[0].argv[-1])

    def test_browser_app_can_be_selected_for_web_destinations(self):
        actions, _ = desktop_macos.workspace_plan({
            "open_claude_desktop": False,
            "work_chats": ["https://chatgpt.com/c/example"],
            "profiles": ["https://github.com/example"],
            "web_links": ["https://docs.python.org/3/"],
            "macos_browser_app": "Firefox",
        })
        self.assertTrue(actions)
        self.assertTrue(all(action.argv[:3] == (desktop_macos.OPEN, "-a", "Firefox")
                            for action in actions))
        self.assertIn("https://docs.python.org/3/", [action.argv[-1] for action in actions])

    def test_claude_desktop_can_be_disabled(self):
        actions, _ = desktop_macos.workspace_plan({"open_claude_desktop": False})
        self.assertFalse(any(action.label == "Claude Desktop" for action in actions))

    def test_dot_can_be_disabled(self):
        actions, _ = desktop_macos.workspace_plan({
            "open_dot": False, "dot_url": "https://chatgpt.com/dots/example"
        })
        self.assertFalse(any("Dot" in action.label for action in actions))

    def test_terminal_quotes_executable_and_directory(self):
        project = Path("/test/Project 'A'; $HOME")
        exe = "/test/cli's tools/claude"
        session = "00000000-0000-4000-8000-000000000001"
        args = desktop_macos.terminal_resume_argv(exe, session, project)
        self.assertEqual(args[:2], (desktop_macos.OSASCRIPT, "-e"))
        self.assertNotIn(str(project), args[2])
        self.assertEqual(shlex.split(args[-1]), ["cd", str(project), "&&", exe, "--resume", session])

    def test_screen_lock_missing_console_and_login(self):
        self.assertTrue(desktop_macos.session_ready({"console": True, "login": True}, "console", "login"))
        for info in (None, {}, {"console": True}, {"login": True},
                     {"console": True, "login": True, "CGSSessionScreenIsLocked": True}):
            self.assertFalse(desktop_macos.session_ready(info, "console", "login"))

    def test_manual_and_workspace_use_macos_backend(self):
        with patch.object(sys, "platform", "darwin"), patch.object(desktop_macos, "run_action") as run:
            launcher.dispatch([("Claude", "claude://")], True)
            run.assert_called_once_with(desktop_macos.Action("Claude", (desktop_macos.OPEN, "-a", "Claude")))
        with patch.object(sys, "platform", "darwin"), patch.object(desktop_macos, "restore_workspace") as restore:
            launcher.restore_confirmed_workspace(False)
            restore.assert_called_once_with(False)


class MacAudioTests(unittest.TestCase):
    def setUp(self):
        self.profile = json.loads((launcher.ROOT / "profile.example.json").read_text(encoding="utf-8-sig"))
        self.rate = 48000
        block = self.rate // 100
        quiet = array("h", [0] * block).tobytes()
        clap = array("h", [12000] + [0] * (block - 1)).tobytes()
        frames = iter([quiet]*6 + [clap] + [quiet]*29 + [clap] + [quiet]*501)
        self.stream = Mock()
        self.stream.read.side_effect = lambda size: (next(frames), False)
        self.context = Mock()
        self.context.__enter__ = Mock(return_value=self.stream)
        self.context.__exit__ = Mock(return_value=False)
        self.settings = {"device": 0, "samplerate": self.rate, "channels": 1}

    def listen(self, guard, *, diagnostic=False, workspace=False):
        audio = SimpleNamespace(query_hostapis=lambda _: {"name": "Core Audio"})
        with (patch.object(sys, "platform", "darwin"),
              patch.dict(sys.modules, {"sounddevice": audio,
                                       "faster_whisper": SimpleNamespace(WhisperModel=Mock())}),
              patch.object(desktop_macos, "require_unlocked", side_effect=guard),
              patch.object(launcher, "capture_format", return_value=({"name": "Test", "hostapi": 0}, self.settings)),
              patch.object(launcher, "open_input", return_value=self.context) as open_input,
              patch.object(launcher.Path, "is_dir", return_value=True),
              patch.object(launcher, "whisper_samples", return_value=object()) as decode,
              patch.object(launcher, "confirm_voice", return_value=True) as confirm,
              patch.object(launcher, "restore_confirmed_workspace") as restore,
              redirect_stdout(StringIO())):
            with self.assertRaisesRegex(RuntimeError, "simulated lock"):
                launcher.listen(self.profile, launcher.Gate(self.profile), [], False,
                                None, diagnostic, False, workspace=workspace)
        return open_input, decode, confirm, restore

    def test_locked_before_capture_skips_open(self):
        def locked():
            raise RuntimeError("simulated lock")

        stream, decode, confirm, restore = self.listen(locked, diagnostic=True)
        for method in (stream, decode, confirm, restore):
            method.assert_not_called()

    def test_lock_after_first_diagnostic_read_closes_stream(self):
        checks = iter([None, None, RuntimeError("simulated lock")])

        def lock_after_open():
            result = next(checks)
            if result:
                raise result

        stream, decode, confirm, restore = self.listen(lock_after_open, diagnostic=True)
        stream.assert_called_once()
        self.context.__exit__.assert_called_once()
        self.stream.read.assert_called_once()
        for method in (decode, confirm, restore):
            method.assert_not_called()

    def test_two_claps_with_voice_reach_macos_workspace_simulation(self):
        def lock_after_workspace():
            if self.context.__exit__.called and self.stream.read.call_count > 500:
                # Let the gate finish and catch the next attempt to open the stream.
                if lock_after_workspace.closed:
                    raise RuntimeError("simulated lock")
                lock_after_workspace.closed = True

        lock_after_workspace.closed = False
        stream, decode, confirm, restore = self.listen(lock_after_workspace, workspace=True)
        stream.assert_called_once()
        decode.assert_called_once()
        self.assertEqual(decode.call_args.args[1:], (48000, 1))
        confirm.assert_called_once()
        restore.assert_called_once_with(False)
