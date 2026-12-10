"""Validation of user-configured workspace destinations."""
import unittest

from workspace_common import split_work_chats, validate_workspace_config


class WorkspaceConfigTests(unittest.TestCase):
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
                       {"windows_web_browser": "firefox"}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                validate_workspace_config(config)

    def test_accepts_safe_general_web_links(self):
        config = {"web_links": ["https://docs.python.org/3/", "https://github.com/example?tab=repositories"]}
        self.assertIs(validate_workspace_config(config), config)
