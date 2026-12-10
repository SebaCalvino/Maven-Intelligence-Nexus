"""Dry-run checks for optional Windows workspace phases."""
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import restore_workspace as windows


class WindowsWorkspaceTests(unittest.TestCase):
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
