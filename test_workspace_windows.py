"""Dry-run checks for optional Windows workspace phases."""
from contextlib import redirect_stdout
from io import StringIO
import unittest
from unittest.mock import patch

import restore_workspace as windows


class WindowsWorkspaceTests(unittest.TestCase):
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
