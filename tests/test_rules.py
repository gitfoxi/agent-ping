import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agent_ping as ap  # noqa: E402

IOREG_IDLE = '''    |   "HIDIdleTime" = 4500000000
    |   "HIDParameters" = {}'''
IOREG_LOCKED = '''+-o Root  <class IORegistryEntry>
    "IOConsoleUsers" = ({"kCGSSessionOnConsoleKey"=Yes,"CGSSessionScreenIsLocked"=Yes,"kCGSSessionUserNameKey"="m"})'''
IOREG_UNLOCKED = '''+-o Root  <class IORegistryEntry>
    "IOConsoleUsers" = ({"kCGSSessionOnConsoleKey"=Yes,"kCGSSessionUserNameKey"="m"})'''


def presence(locked=False, idle=0, sitting=False):
    return ap.Presence(locked=locked, idle_seconds=idle, sitting=sitting)


class ParseTests(unittest.TestCase):
    def test_parse_idle(self):
        self.assertEqual(ap.parse_idle(IOREG_IDLE), 4.5)

    def test_parse_idle_missing(self):
        self.assertEqual(ap.parse_idle("nothing here"), 0.0)

    def test_parse_locked(self):
        self.assertTrue(ap.parse_locked(IOREG_LOCKED))
        self.assertFalse(ap.parse_locked(IOREG_UNLOCKED))


class AwayTests(unittest.TestCase):
    def test_idle_threshold(self):
        cfg = ap.Config()
        self.assertFalse(ap.is_away(presence(idle=179), cfg))
        self.assertTrue(ap.is_away(presence(idle=180), cfg))

    def test_locked_is_away(self):
        self.assertTrue(ap.is_away(presence(locked=True), ap.Config()))

    def test_sitting_is_present(self):
        self.assertFalse(ap.is_away(presence(idle=999, sitting=True), ap.Config()))


T0 = 1000.0
AWAY = presence(idle=999)
HERE = presence(idle=0)


class DecideTests(unittest.TestCase):
    def d(self, event, after, p):
        return ap.decide(event, T0, T0 + after, p, ap.Config())

    def test_finished_present_waits(self):
        self.assertEqual(self.d("finished", 60, HERE), "wait")

    def test_finished_away_pings(self):
        self.assertEqual(self.d("finished", 60, AWAY), "ping")

    def test_finished_present_expires_at_window(self):
        self.assertEqual(self.d("finished", 15 * 60, HERE), "expire")

    def test_finished_away_after_window_expires(self):  # RF5
        self.assertEqual(self.d("finished", 15 * 60 + 1, AWAY), "expire")

    def test_failed_is_stopped(self):
        self.assertEqual(self.d("failed", 15 * 60, HERE), "expire")

    def test_permission_present_pings_at_m(self):
        self.assertEqual(self.d("permission", 5 * 60 - 1, HERE), "wait")
        self.assertEqual(self.d("permission", 5 * 60, HERE), "ping")

    def test_question_away_pings(self):
        self.assertEqual(self.d("question", 10, AWAY), "ping")

    def test_blocked_after_long_sleep_still_pings(self):  # RF5
        self.assertEqual(self.d("permission", 11 * 3600, AWAY), "ping")

    def test_blocked_expires_at_max(self):  # RF5
        self.assertEqual(self.d("permission", 12 * 3600, AWAY), "expire")
        self.assertEqual(self.d("question", 12 * 3600, HERE), "expire")


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old = os.environ.get("AGENT_PING_CONFIG")
        self.addCleanup(self.restore)

    def restore(self):
        if self.old is None:
            os.environ.pop("AGENT_PING_CONFIG", None)
        else:
            os.environ["AGENT_PING_CONFIG"] = self.old

    def test_missing_file_gives_defaults(self):
        os.environ["AGENT_PING_CONFIG"] = os.path.join(self.tmp.name, "nope.json")
        self.assertEqual(ap.load_config(), ap.Config())

    def test_values_and_unknown_keys(self):
        path = os.path.join(self.tmp.name, "c.json")
        Path(path).write_text(json.dumps({"topic": "x", "idle_minutes": 1, "bogus": 2}))
        os.environ["AGENT_PING_CONFIG"] = path
        cfg = ap.load_config()
        self.assertEqual(cfg.topic, "x")
        self.assertEqual(cfg.idle_minutes, 1)


if __name__ == "__main__":
    unittest.main()
