"""Validation of user-configured workspace destinations."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import workspace_common
from workspace_common import split_work_chats, validate_workspace_config


class WorkspaceConfigTests(unittest.TestCase):
    def test_recent_claude_sessions_can_filter_selected_ids(self):
        ids = ["00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002"]
        with TemporaryDirectory() as directory:
            projects = Path(directory) / "projects"
            project = projects / "demo"
            project.mkdir(parents=True)
            for ident in ids:
                (project / f"{ident}.jsonl").write_text(
                    '{"entrypoint":"cli","cwd":' + json.dumps(directory) + '}\n', encoding="utf-8")
            sessions = workspace_common.recent_claude_sessions(
                projects, limit=2, entrypoint="cli", include=[ids[0]])
        self.assertEqual([ident for ident, _ in sessions], [ids[0]])

    def test_alternate_workspace_file_can_be_selected(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "team.json"
            path.write_text('{"open_dot": false, "web_links": ["https://example.org/"]}', encoding="utf-8")
            with patch.dict(os.environ, {"MAVEN_WORKSPACE_CONFIG": str(path)}):
                self.assertEqual(workspace_common.workspace_settings()["web_links"],
                                 ["https://example.org/"])
            with (patch.object(workspace_common, "ROOT", Path(directory)),
                  patch.dict(os.environ, {"MAVEN_WORKSPACE_CONFIG": "team.json"})):
                self.assertFalse(workspace_common.workspace_settings()["open_dot"])
            with patch.dict(os.environ, {"MAVEN_WORKSPACE_CONFIG": str(path) + ".missing"}):
                with self.assertRaises(FileNotFoundError):
                    workspace_common.workspace_settings()

    def test_mixed_chats_keep_local_threads_out_of_browser(self):
        local = "https://chatgpt.com/local/00000000-0000-4000-8000-000000000001"
        web = "https://chatgpt.com/c/example"
        self.assertEqual(split_work_chats([web, local]), ([local], [web]))

    def test_accepts_more_than_old_fixed_limits(self):
        config = {
            "work_chats": [f"https://chatgpt.com/c/chat-{i}" for i in range(6)],
            "claude_code": [f"https://claude.ai/code/session_{i}" for i in range(6)],
            "profiles": [f"https://github.com/example-{i}" for i in range(6)],
        }
        self.assertIs(validate_workspace_config(config), config)

    def test_rejects_invalid_types_and_destinations(self):
        for config in ([], {"work_chats": "https://chatgpt.com/c/example"},
                       {"profiles": ["https://example.com/untrusted"]},
                       {"work_chats": ["https://chatgpt.com/local/new"]},
                       {"web_links": "https://example.com"},
                       {"web_links": ["http://example.com"]},
                       {"web_links": ["https://user:pass@example.com"]},
                       {"claude_code": [42]}, {"open_claude_desktop": "false"},
                       {"open_claude_terminal": "false"}, {"open_dot": "false"},
                       {"windows_output_volume": True}, {"windows_output_volume": 101},
                       {"windows_primary_display": ""},
                       {"windows_secondary_display": 42},
                       {"windows_primary_display": "DISPLAY1", "windows_secondary_display": "DISPLAY1"},
                       {"windows_web_browser": "firefox"},
                       {"windows_claude_cli_session": "not-a-uuid"},
                       {"windows_claude_cli_session": 123},
                       {"windows_claude_desktop_session": "not-a-uuid"},
                       {"windows_claude_desktop_session": 123}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                validate_workspace_config(config)

    def test_accepts_safe_general_web_links(self):
        config = {"web_links": ["https://docs.python.org/3/", "https://github.com/example?tab=repositories"]}
        self.assertIs(validate_workspace_config(config), config)
