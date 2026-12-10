"""Dry-run checks for optional Windows workspace phases."""
from contextlib import redirect_stdout
from contextlib import closing
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import call, patch

import restore_workspace as windows


class WindowsWorkspaceTests(unittest.TestCase):
    def test_windows_desktop_phase_uses_selected_claude_session(self):
        ident = "00000000-0000-4000-8000-000000000001"
        config = {"windows_claude_desktop_session": ident,
                  "open_claude_terminal": False, "open_dot": False,
                  "windows_output_volume": None}
        with (patch.object(windows, "workspace_settings", return_value=config),
              patch.object(windows, "monitor_areas", return_value={"primary": (0, 0, 1000, 800)}),
              patch.object(windows, "app_windows", return_value={123}),
              patch.object(windows, "latest_claude", return_value=(ident, Path.cwd(), "Chosen")) as chosen,
              patch.object(windows, "select_session") as selected,
              patch.object(windows, "arrange_claude_desktop"),
              redirect_stdout(StringIO())):
            windows.restore_workspace(True)
        self.assertEqual(chosen.call_args.args[1:], ("claude-desktop", ident))
        selected.assert_called_once_with("Chosen", "Claude")

    def test_windows_terminal_phase_uses_selected_session(self):
        ident = "00000000-0000-4000-8000-000000000001"
        config = {"windows_claude_cli_session": ident, "open_claude_desktop": False,
                  "open_dot": False, "windows_output_volume": None}
        with (patch.object(windows, "workspace_settings", return_value=config),
              patch.object(windows, "monitor_areas", return_value={"primary": (0, 0, 1000, 800)}),
              patch.object(windows, "latest_claude", return_value=(ident, Path.cwd(), "Chat")) as chosen,
              patch.object(windows, "open_terminal", return_value="reapertura solicitada"),
              patch.object(windows, "arrange_claude_terminal"),
              redirect_stdout(StringIO())):
            windows.restore_workspace(True)
        self.assertEqual(chosen.call_args.args[1:], ("cli", ident))

    def test_selects_exact_older_claude_cli_session(self):
        ids = ["00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002"]
        with TemporaryDirectory() as directory:
            projects = Path(directory) / "projects"
            project = projects / "demo"
            project.mkdir(parents=True)
            for ident in ids:
                entry = {"type": "user", "entrypoint": "cli", "cwd": directory,
                         "timestamp": "2026-12-10T10:00:00Z", "message": {"content": "hello"}}
                (project / f"{ident}.jsonl").write_text(json.dumps(entry) + "\n", encoding="utf-8")
            chosen, cwd, _ = windows.latest_claude(projects, "cli", ids[0])
            self.assertEqual((chosen, cwd), (ids[0], Path(directory)))
            with self.assertRaises(RuntimeError):
                windows.latest_claude(projects, "cli", "00000000-0000-4000-8000-000000000003")

    def test_user_can_choose_primary_and_secondary_displays(self):
        output = StringIO()
        config = {"windows_primary_display": "DISPLAY2",
                  "windows_secondary_display": "DISPLAY1", "open_dot": False}
        monitors = {"DISPLAY1": (0, 0, 1000, 800), "DISPLAY2": (1000, 0, 1000, 800)}
        with (patch.object(windows, "workspace_settings", return_value=config),
              patch.object(windows, "monitor_areas", return_value=monitors),
              redirect_stdout(output)):
            windows.restore_workspace(False)
        self.assertIn("Principal (DISPLAY2)", output.getvalue())
        self.assertIn("Segunda (DISPLAY1)", output.getvalue())
        self.assertIn("Monitores detectados: DISPLAY1, DISPLAY2", output.getvalue())
        missing_output = StringIO()
        with (patch.object(windows, "workspace_settings", return_value={
                "windows_primary_display": "MISSING"}),
              patch.object(windows, "monitor_areas", return_value=monitors),
              redirect_stdout(missing_output),
              self.assertRaises(ValueError)):
            windows.restore_workspace(False)
        self.assertIn("DISPLAY1, DISPLAY2", missing_output.getvalue())

    def test_local_codex_chats_open_requested_threads_in_order(self):
        ids = ["00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002"]
        config = {"work_chats": [f"https://chatgpt.com/local/{ident}" for ident in ids],
                  "open_claude_desktop": False, "open_claude_terminal": False,
                  "open_dot": False, "windows_output_volume": None}
        with (patch.object(windows, "workspace_settings", return_value=config),
              patch.object(windows, "monitor_areas", return_value={"primary": (0, 0, 1000, 800)}),
              patch.object(windows, "restore_codex") as restore,
              redirect_stdout(StringIO())):
            windows.restore_workspace(True)
        self.assertEqual(restore.call_args_list, [call(None, ident) for ident in ids])

    def test_codex_thread_selects_explicit_verified_id(self):
        with TemporaryDirectory() as directory:
            db_path = Path(directory) / ".codex" / "state_5.sqlite"
            db_path.parent.mkdir()
            with closing(sqlite3.connect(db_path)) as db, db:
                db.execute("""CREATE TABLE threads (id TEXT, name TEXT, title TEXT, archived INTEGER,
                    has_user_event INTEGER, first_user_message TEXT, originator TEXT, thread_source TEXT,
                    recency_at_ms INTEGER, updated_at_ms INTEGER, updated_at INTEGER)""")
                for index in (1, 2):
                    db.execute("INSERT INTO threads VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
                        f"00000000-0000-4000-8000-00000000000{index}", f"Chat {index}", "",
                        0, 1, "hi", "Codex Desktop", "user", index, index, index))
            with patch.object(Path, "home", return_value=Path(directory)):
                ident, title = windows.codex_thread("00000000-0000-4000-8000-000000000001")
                self.assertEqual((str(ident), title), ("00000000-0000-4000-8000-000000000001", "Chat 1"))
                with self.assertRaises(RuntimeError):
                    windows.codex_thread("00000000-0000-4000-8000-000000000003")

    def test_finds_chrome_installed_for_current_user(self):
        with TemporaryDirectory() as directory:
            chrome = Path(directory) / "Google/Chrome/Application/chrome.exe"
            chrome.parent.mkdir(parents=True)
            chrome.touch()
            with patch.dict(os.environ, {"ProgramFiles": str(Path(directory) / "missing"),
                                         "LOCALAPPDATA": directory}, clear=True):
                self.assertEqual(windows.chrome_path(), chrome)

    def test_edge_can_open_general_workspace_pages(self):
        with TemporaryDirectory() as directory:
            edge = Path(directory) / "Microsoft/Edge/Application/msedge.exe"
            edge.parent.mkdir(parents=True)
            edge.touch()
            with patch.dict(os.environ, {"ProgramFiles": str(Path(directory) / "missing"),
                                         "LOCALAPPDATA": directory}, clear=True):
                self.assertEqual(windows.browser_path("edge"), edge)
            config = {"windows_web_browser": "edge", "web_links": ["https://docs.python.org/3/"],
                      "open_dot": False, "open_claude_desktop": False,
                      "open_claude_terminal": False, "windows_output_volume": None}
            with (patch.object(windows, "workspace_settings", return_value=config),
                  patch.object(windows, "monitor_areas", return_value={"primary": (0, 0, 1000, 800)}),
                  patch.object(windows, "browser_path", return_value=edge) as selected,
                  patch.object(windows.subprocess, "Popen") as opened,
                  redirect_stdout(StringIO())):
                windows.restore_workspace(True)
            selected.assert_called_once_with("edge")
            opened.assert_called_once_with([str(edge), "--new-window", "https://docs.python.org/3/"])

    def test_output_volume_can_be_skipped_or_customized(self):
        for volume, expected in ((None, None), (25, "Simulacion: Volumen general de Windows al 25 %")):
            with self.subTest(volume=volume):
                output = StringIO()
                with (patch.object(windows, "workspace_settings", return_value={"windows_output_volume": volume}),
                      patch.object(windows, "monitor_areas", return_value={"primary": (0, 0, 1000, 800)}),
                      redirect_stdout(output)):
                    windows.restore_workspace(False)
                if expected:
                    self.assertIn(expected, output.getvalue())
                else:
                    self.assertNotIn("Volumen general de Windows", output.getvalue())

    def test_general_web_links_appear_in_windows_dry_run(self):
        output = StringIO()
        with (patch.object(windows, "workspace_settings", return_value={
                "web_links": ["https://docs.python.org/3/"], "open_dot": False}),
              patch.object(windows, "monitor_areas", return_value={"primary": (0, 0, 1000, 800)}),
              redirect_stdout(output)):
            windows.restore_workspace(False)
        self.assertIn("Enlaces web del espacio de trabajo", output.getvalue())

    def test_can_skip_dot_without_disabling_other_phases(self):
        output = StringIO()
        with (patch.object(windows, "workspace_settings", return_value={"open_dot": False}),
              patch.object(windows, "monitor_areas", return_value={"primary": (0, 0, 1000, 800)}),
              redirect_stdout(output)):
            windows.restore_workspace(False)
        self.assertNotIn("Simulacion: Chat de tu Dot", output.getvalue())
        self.assertIn("Simulacion: Claude Desktop", output.getvalue())

    def test_can_skip_claude_code_terminal(self):
        output = StringIO()
        with (patch.object(windows, "workspace_settings", return_value={"open_claude_terminal": False}),
              patch.object(windows, "monitor_areas", return_value={"primary": (0, 0, 1000, 800)}),
              redirect_stdout(output)):
            windows.restore_workspace(False)
        self.assertNotIn("Simulacion: Claude Code terminal", output.getvalue())
        self.assertIn("Simulacion: Claude Desktop", output.getvalue())
