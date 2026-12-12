import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agent_ping as ap  # noqa: E402

AWAY = ap.Presence(locked=False, idle_seconds=999, sitting=False)
HERE = ap.Presence(locked=False, idle_seconds=0, sitting=False)


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


class Recorder:
    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail

    def __call__(self, cfg, title, body, priority, click):
        self.calls.append((title, body, priority, click))
        if self.fail:
            raise self.fail


class HomeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        old = os.environ.get(ap.HOME_ENV)
        os.environ[ap.HOME_ENV] = self.tmp.name
        self.addCleanup(lambda: os.environ.__setitem__(ap.HOME_ENV, old) if old else os.environ.pop(ap.HOME_ENV, None))
        self.spawned = []

    def spawn(self, key, token):
        self.spawned.append((key, token))

    def event(self, event, session="s1", cwd="/x/proj", **kw):
        ap.handle_event(event, "claude-code", session, cwd, spawn=self.spawn, **kw)

    def waiter(self, key, token, presence, clock, sender):
        ap.run_waiter(key, token, ap.Config(), now=clock.now, sleep=clock.sleep,
                      presence=lambda cfg: presence, sender=sender)


class EventTests(HomeCase):
    def test_answered_without_wait_spawns_nothing(self):  # RF1
        self.event("answered")
        self.assertEqual(self.spawned, [])
        self.assertEqual(ap.all_waits(), [])

    def test_event_writes_wait_and_spawns(self):
        self.event("finished")
        key, token = self.spawned[0]
        wait = ap.read_wait(key)
        self.assertEqual(wait.event, "finished")
        self.assertEqual(wait.token, token)
        self.assertEqual(wait.cwd, "/x/proj")

    def test_answered_removes_wait(self):
        self.event("question")
        self.event("answered")
        self.assertEqual(ap.all_waits(), [])
        self.assertEqual(len(self.spawned), 1)


class WaiterTests(HomeCase):
    def test_refire_replaces_token(self):  # RF3
        self.event("finished")
        self.event("finished")
        (key, first), (_, second) = self.spawned
        self.assertNotEqual(first, second)
        sender = Recorder()
        self.waiter(key, first, AWAY, Clock(), sender)
        self.assertEqual(sender.calls, [])
        self.assertIsNotNone(ap.read_wait(key))

    def test_waiter_pings_when_away(self):
        self.event("finished")
        key, token = self.spawned[0]
        sender = Recorder()
        self.waiter(key, token, AWAY, Clock(ap.read_wait(key).started), sender)
        self.assertEqual(len(sender.calls), 1)
        self.assertIsNone(ap.read_wait(key))

    def test_waiter_expires_stopped_when_present(self):
        self.event("finished")
        key, token = self.spawned[0]
        sender = Recorder()
        self.waiter(key, token, HERE, Clock(ap.read_wait(key).started), sender)
        self.assertEqual(sender.calls, [])
        self.assertIsNone(ap.read_wait(key))

    def test_blocked_present_pings_after_m(self):
        self.event("permission")
        key, token = self.spawned[0]
        started = ap.read_wait(key).started
        clock = Clock(started)
        sender = Recorder()
        self.waiter(key, token, HERE, clock, sender)
        self.assertEqual(len(sender.calls), 1)
        self.assertGreaterEqual(clock.t - started, 5 * 60)
        self.assertLess(clock.t - started, 5 * 60 + 10)

    def test_batch_sends_one_push(self):
        for s in ("a", "b", "c"):
            self.event("finished", session=s, cwd=f"/x/{s}")
        key, token = self.spawned[0]
        sender = Recorder()
        self.waiter(key, token, AWAY, Clock(ap.read_wait(key).started), sender)
        self.assertEqual(len(sender.calls), 1)
        self.assertEqual(ap.all_waits(), [])

    def test_send_failure_marks_failed_and_logs(self):  # RF4
        self.event("question")
        key, token = self.spawned[0]
        sender = Recorder(fail=OSError("down"))
        self.waiter(key, token, AWAY, Clock(ap.read_wait(key).started), sender)
        self.assertEqual(ap.read_wait(key).status, "failed")
        log = (Path(self.tmp.name) / "agent-ping.log").read_text()
        self.assertIn("down", log)

    def test_failed_wait_is_not_resent(self):
        self.event("question")
        key, token = self.spawned[0]
        self.waiter(key, token, AWAY, Clock(ap.read_wait(key).started), Recorder(fail=OSError("down")))
        sender = Recorder()
        ap.flush_due(ap.Config(), ap.read_wait(key).started, AWAY, sender)
        self.assertEqual(sender.calls, [])


class ReviewFixTests(HomeCase):
    def test_wait_replaced_during_send_survives(self):  # review #1
        self.event("finished")
        key, token = self.spawned[0]

        def sender(cfg, title, body, priority, click):
            self.event("permission")  # a new event lands while the push is in flight

        self.waiter(key, token, AWAY, Clock(ap.read_wait(key).started), sender)
        survivor = ap.read_wait(key)
        self.assertIsNotNone(survivor)
        self.assertEqual(survivor.event, "permission")
        self.assertEqual(survivor.status, "waiting")

    def test_failed_send_does_not_clobber_newer_wait(self):  # review #1
        self.event("finished")
        key, token = self.spawned[0]

        def sender(cfg, title, body, priority, click):
            self.event("question")
            raise OSError("down")

        self.waiter(key, token, AWAY, Clock(ap.read_wait(key).started), sender)
        self.assertEqual(ap.read_wait(key).event, "question")
        self.assertEqual(ap.read_wait(key).status, "waiting")

    def test_sibling_tool_does_not_clear_permission(self):  # review #2
        self.event("permission", tool="Bash")
        self.event("answered", tool="Read")
        self.assertIsNotNone(ap.read_wait(ap.session_key("claude-code", "s1", "")))

    def test_same_tool_clears_permission(self):  # review #2
        self.event("permission", tool="Bash")
        self.event("answered", tool="Bash")
        self.assertEqual(ap.all_waits(), [])

    def test_any_tool_clears_finished(self):  # review #2
        self.event("finished")
        self.event("answered", tool="Read")
        self.assertEqual(ap.all_waits(), [])

    def test_prompt_clears_permission(self):  # review #2
        self.event("permission", tool="Bash")
        self.event("answered")
        self.assertEqual(ap.all_waits(), [])

    def test_waiter_survives_presence_error(self):  # review #3
        self.event("question")
        key, token = self.spawned[0]
        calls = []

        def flaky(cfg):
            calls.append(1)
            if len(calls) == 1:
                raise OSError("ioreg timed out")
            return AWAY

        sender = Recorder()
        ap.run_waiter(key, token, ap.Config(), now=Clock(ap.read_wait(key).started).now,
                      sleep=lambda s: None, presence=flaky, sender=sender)
        self.assertEqual(len(sender.calls), 1)
        self.assertIn("ioreg timed out", (Path(self.tmp.name) / "agent-ping.log").read_text())


class CliTests(unittest.TestCase):
    def test_event_cli_never_fails(self):  # RF2
        old = os.environ.get(ap.HOME_ENV)
        os.environ[ap.HOME_ENV] = "/dev/null/agent-ping"
        try:
            self.assertEqual(ap.main(["event", "finished", "--harness", "x"]), 0)
        finally:
            if old:
                os.environ[ap.HOME_ENV] = old
            else:
                os.environ.pop(ap.HOME_ENV, None)


class KeyTests(unittest.TestCase):
    def test_cwd_key_is_stable_and_distinct(self):
        self.assertEqual(ap.session_key("pi", "", "/a/b"), ap.session_key("pi", "", "/a/b"))
        self.assertNotEqual(ap.session_key("pi", "", "/a/b"), ap.session_key("pi", "", "/a/c"))

    def test_unsafe_characters(self):
        self.assertEqual(ap.session_key("x", "a/b", ""), "x-a_b")


if __name__ == "__main__":
    unittest.main()
