import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agent_ping as ap  # noqa: E402

NOW = 10_000.0


def wait(event="question", harness="pi", cwd="/x/soft-gaze", minutes=5, label="", link="", key=None):
    return ap.Wait(key=key or f"{harness}-{cwd}", harness=harness, session="", cwd=cwd, label=label,
                   event=event, started=NOW - minutes * 60, token="t", link=link)


class FormatTests(unittest.TestCase):
    def test_single_question(self):
        self.assertEqual(ap.format_push([wait()], NOW),
                         ("Pi · soft-gaze", "asked a question · waiting 5 min", 4, ""))

    def test_single_finished_with_label_and_link(self):
        title, body, priority, click = ap.format_push(
            [wait("finished", "claude-code", "/p/agent-ping", 3, label="design", link="https://x")], NOW)
        self.assertEqual(title, "Claude Code · agent-ping · design")
        self.assertEqual(body, "finished · waiting 3 min")
        self.assertEqual(priority, 3)
        self.assertEqual(click, "https://x")

    def test_several(self):
        waits = [wait("finished", "claude-code", "/p/a", 4, link="https://a", key="1"),
                 wait("permission", "pi", "/p/b", 6, key="2"),
                 wait("failed", "zed", "/p/c", 1, key="3")]
        title, body, priority, click = ap.format_push(waits, NOW)
        self.assertEqual(title, "3 agents waiting")
        self.assertEqual(body.splitlines(), [
            "Claude Code · a · finished · 4 min",
            "Pi · b · needs permission · 6 min",
            "Zed · c · failed · 1 min",
        ])
        self.assertEqual(priority, 4)
        self.assertEqual(click, "https://a")  # exactly one wait has a link

    def test_unknown_harness_shows_raw_name(self):
        self.assertTrue(ap.format_push([wait(harness="codex")], NOW)[0].startswith("codex · "))


class Handler(BaseHTTPRequestHandler):
    status = 200
    received = []

    def do_POST(self):
        length = int(self.headers["Content-Length"])
        Handler.received.append((self.path, json.loads(self.rfile.read(length))))
        self.send_response(Handler.status)
        self.end_headers()

    def log_message(self, *args):
        pass


class NtfyTests(unittest.TestCase):
    def setUp(self):
        Handler.received = []
        Handler.status = 200
        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.cfg = ap.Config(topic="t123", server=f"http://127.0.0.1:{self.server.server_port}")

    def test_posts_json(self):
        ap.send_ntfy(self.cfg, "Pi · soft-gaze", "asked a question", 4, "https://x")
        path, payload = Handler.received[0]
        self.assertEqual(path, "/")
        self.assertEqual(payload["topic"], "t123")
        self.assertEqual(payload["title"], "Pi · soft-gaze")
        self.assertEqual(payload["message"], "asked a question")
        self.assertEqual(payload["priority"], 4)
        self.assertEqual(payload["click"], "https://x")

    def test_no_click_when_empty(self):
        ap.send_ntfy(self.cfg, "t", "b", 3, "")
        self.assertNotIn("click", Handler.received[0][1])

    def test_http_error_raises(self):
        Handler.status = 500
        with self.assertRaises(Exception):
            ap.send_ntfy(self.cfg, "t", "b", 3, "")

    def test_empty_topic_raises(self):
        with self.assertRaises(ValueError):
            ap.send_ntfy(ap.Config(), "t", "b", 3, "")


if __name__ == "__main__":
    unittest.main()
