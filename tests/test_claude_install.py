import copy
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "recipes" / "claude-code"))
import agent_ping as ap  # noqa: E402
import install  # noqa: E402

DESKTOP_ENV = {"CLAUDE_CODE_ENTRYPOINT": "claude-desktop", "CLAUDE_CODE_SESSION_ATTENDED": "1"}


class MappingTests(unittest.TestCase):
    def ev(self, name, **extra):
        return ap.claude_code_event({"hook_event_name": name, **extra})

    def test_mapping(self):
        self.assertEqual(self.ev("Stop"), "finished")
        self.assertEqual(self.ev("StopFailure"), "failed")
        self.assertEqual(self.ev("PermissionRequest"), "permission")
        self.assertEqual(self.ev("PreToolUse", tool_name="AskUserQuestion"), "question")
        self.assertEqual(self.ev("UserPromptSubmit"), "answered")
        self.assertEqual(self.ev("PostToolUse", tool_name="Bash"), "answered")

    def test_other_tools_and_events_ignored(self):
        self.assertIsNone(self.ev("PreToolUse", tool_name="Bash"))
        self.assertIsNone(self.ev("SessionStart"))
        self.assertIsNone(ap.claude_code_event({}))


class ToolTests(unittest.TestCase):
    def test_hook_passes_tool_name(self):  # review #2
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, ap.HOME_ENV: tmp, "AGENT_PING_DRY_RUN": "1", "AGENT_PING_FAKE_IDLE": "0", **DESKTOP_ENV}
            run = lambda p: subprocess.run([sys.executable, str(ROOT / "agent_ping.py"), "claude-code"],
                                           input=json.dumps(p), text=True, env=env, timeout=10)
            base = {"session_id": "abc", "cwd": "/x/proj"}
            run({**base, "hook_event_name": "PermissionRequest", "tool_name": "Bash"})
            run({**base, "hook_event_name": "PostToolUse", "tool_name": "Read"})
            self.assertTrue((Path(tmp) / "waits" / "claude-code-abc.json").exists())
            run({**base, "hook_event_name": "PostToolUse", "tool_name": "Bash"})
            self.assertFalse((Path(tmp) / "waits" / "claude-code-abc.json").exists())
            run({**base, "hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion"})
            run({**base, "hook_event_name": "PostToolUse", "tool_name": "Read"})
            self.assertTrue((Path(tmp) / "waits" / "claude-code-abc.json").exists())


class HeadlessTests(unittest.TestCase):
    def test_desktop_and_terminal_are_attended(self):
        self.assertFalse(ap.is_headless({}, DESKTOP_ENV))
        self.assertFalse(ap.is_headless({}, {"CLAUDE_CODE_ENTRYPOINT": "cli"}))

    def test_unattended_and_sdk_are_headless(self):
        self.assertTrue(ap.is_headless({}, {"CLAUDE_CODE_ENTRYPOINT": "claude-desktop",
                                            "CLAUDE_CODE_SESSION_ATTENDED": "0"}))
        self.assertTrue(ap.is_headless({}, {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}))


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = {**os.environ, ap.HOME_ENV: self.tmp.name, "AGENT_PING_DRY_RUN": "1",
                    "AGENT_PING_FAKE_IDLE": "0", **DESKTOP_ENV}

    def run_hook(self, stdin, env=None):
        return subprocess.run([sys.executable, str(ROOT / "agent_ping.py"), "claude-code"],
                              input=stdin, text=True, capture_output=True, env=env or self.env, timeout=10)

    def test_stop_writes_wait(self):
        payload = {"hook_event_name": "Stop", "session_id": "abc", "cwd": "/x/proj"}
        result = self.run_hook(json.dumps(payload))
        self.assertEqual(result.returncode, 0)
        files = list((Path(self.tmp.name) / "waits").glob("*.json"))
        self.assertEqual([f.name for f in files], ["claude-code-abc.json"])

    def test_headless_writes_nothing(self):
        payload = {"hook_event_name": "Stop", "session_id": "abc", "cwd": "/x/proj"}
        env = {**self.env, "CLAUDE_CODE_SESSION_ATTENDED": "0"}
        self.run_hook(json.dumps(payload), env)
        self.assertFalse((Path(self.tmp.name) / "waits").exists())

    def test_malformed_stdin_exits_zero_and_logs(self):  # RF2
        result = self.run_hook("{not json")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("claude-code", (Path(self.tmp.name) / "agent-ping.log").read_text())


EXISTING = {
    "hooks": {
        "Stop": [{"hooks": [{"type": "command", "command": "\"/x/it2\" handle-agent-hook"}]},
                 {"hooks": [{"type": "command", "command": "touch nudge # soft-gaze"}]}],
        "PreToolUse": [{"matcher": "AskUserQuestion",
                        "hooks": [{"type": "command", "command": "touch nudge # soft-gaze"}]}],
    },
    "model": "opus",
}


class InstallerTests(unittest.TestCase):
    def test_install_then_remove_restores(self):
        after = install.with_ours(copy.deepcopy(EXISTING), "/p/agent_ping.py")
        self.assertEqual(install.without_ours(after), EXISTING)

    def test_install_adds_every_event(self):
        after = install.with_ours(copy.deepcopy(EXISTING), "/p/agent_ping.py")
        for event, matcher in install.EVENTS:
            ours = [g for g in after["hooks"][event]
                    if any(h["command"].endswith(install.MARK) for h in g["hooks"])]
            self.assertEqual(len(ours), 1, event)
            self.assertEqual(ours[0].get("matcher"), matcher)
            self.assertEqual(ours[0]["hooks"][0]["command"], '"/p/agent_ping.py" claude-code # agent-ping')

    def test_install_twice_no_duplicates(self):
        once = install.with_ours(copy.deepcopy(EXISTING), "/p/agent_ping.py")
        self.assertEqual(install.with_ours(copy.deepcopy(once), "/p/agent_ping.py"), once)

    def test_main_on_file_backs_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            path.write_text(json.dumps(EXISTING))
            install.main(["install", "--settings", str(path)])
            self.assertTrue(list(Path(tmp).glob("settings.json.bak-*")))
            install.main(["remove", "--settings", str(path)])
            self.assertEqual(json.loads(path.read_text()), EXISTING)

    def test_invalid_json_left_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            path.write_text("{oops")
            with self.assertRaises(SystemExit):
                install.main(["install", "--settings", str(path)])
            self.assertEqual(path.read_text(), "{oops")


if __name__ == "__main__":
    unittest.main()
