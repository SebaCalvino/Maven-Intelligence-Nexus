"""Dry-run checks for optional Windows workspace phases."""
from contextlib import redirect_stdout
from io import StringIO
import os
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import UUID

import restore_workspace as windows


class WindowsWorkspaceTests(unittest.TestCase):
    def test_first_available_configured_codex_thread_wins(self):
        prefix = "https://chatgpt.com/local/"
        archived = "00000000-0000-4000-8000-000000000001"
        wanted = "00000000-0000-4000-8000-000000000002"
        later = "00000000-0000-4000-8000-000000000003"
        unrelated = "00000000-0000-4000-8000-000000000004"
        missing = "00000000-0000-4000-8000-000000000005"
        with TemporaryDirectory() as directory:
            db_path = Path(directory) / "fixture.sqlite"
            db = sqlite3.connect(db_path)
            try:
                with db:
                    db.execute("""CREATE TABLE threads (id TEXT, name TEXT, title TEXT,
                        archived INTEGER, has_user_event INTEGER, first_user_message TEXT,
                        originator TEXT, thread_source TEXT, recency_at_ms INTEGER)""")
                    db.executemany("INSERT INTO threads VALUES (?, ?, ?, ?, 1, '', 'Codex Desktop', 'user', ?)",
                                   [(archived, "", "Archived", 1, 50), (wanted, "Chosen", "", 0, 10),
                                    (later, "", "Other configured", 0, 30), (unrelated, "", "Unrelated", 0, 40)])
            finally:
                db.close()
            self.assertEqual(
                windows.configured_codex([prefix + ident for ident in (missing, archived, wanted, later)],
                                         db_path=db_path),
                (UUID(wanted), "Chosen"),
            )
            with self.assertRaisesRegex(RuntimeError, "Ninguno"):
                windows.configured_codex([prefix + missing], db_path=db_path)

    def test_windows_restore_requests_configured_uuid(self):
        ident = UUID("00000000-0000-4000-8000-000000000001")
        links = [f"https://chatgpt.com/local/{ident}"]
        config = {"work_chats": links, "open_dot": False, "open_claude_desktop": False,
                  "open_claude_terminal": False, "windows_output_volume": None}
        with (patch.object(windows, "workspace_settings", return_value=config),
              patch.object(windows, "monitor_areas", return_value={"primary": (0, 0, 1000, 800)}),
              patch.object(windows, "configured_codex", return_value=(ident, "Configured")) as lookup,
              patch.object(windows.os, "startfile", create=True) as open_thread,
              patch.object(windows, "select_session") as verify,
              patch.object(windows, "arrange_unique"), redirect_stdout(StringIO())):
            windows.restore_workspace(True)
        lookup.assert_called_once_with(links)
        open_thread.assert_called_once_with(f"codex://threads/{ident}")
        verify.assert_called_once_with("Configured", "Codex", verify_only=True)

    def test_finds_chrome_installed_for_current_user(self):
        with TemporaryDirectory() as directory:
            chrome = Path(directory) / "Google/Chrome/Application/chrome.exe"
            chrome.parent.mkdir(parents=True)
            chrome.touch()
            with patch.dict(os.environ, {"ProgramFiles": str(Path(directory) / "missing"),
                                         "LOCALAPPDATA": directory}, clear=True):
                self.assertEqual(windows.chrome_path(), chrome)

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
