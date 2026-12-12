#!/usr/bin/env python3
"""agent-ping: tell Michael's phone when an agent is waiting on him.

A harness's hook runs `agent_ping.py event <event> ...` (or a recipe
subcommand such as `claude-code`). The script records a wait for that
session, starts a detached waiter, and exits at once. The waiter watches
whether he is away (screen locked or idle) and pings through ntfy.

Design: docs/superpowers/specs/2026-12-12-agent-ping-design.md
"""
import argparse
import dataclasses
import fcntl
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

HOME_ENV = "AGENT_PING_HOME"
CONFIG_ENV = "AGENT_PING_CONFIG"

BLOCKED = {"permission", "question"}
STOPPED = {"finished", "failed"}


# ---------------------------------------------------------------- config

@dataclass
class Config:
    topic: str = ""
    server: str = "https://ntfy.sh"
    sender: str = "ntfy"
    idle_minutes: float = 3
    blocked_minutes: float = 5
    stopped_window_minutes: float = 15
    max_hours: float = 12
    poll_seconds: float = 5
    sitting_marker: str = ""


def state_dir() -> Path:
    env = os.environ.get(HOME_ENV)
    if env:
        return Path(env)
    return Path.home() / "Library" / "Application Support" / "agent-ping"


def config_path() -> Path:
    env = os.environ.get(CONFIG_ENV)
    if env:
        return Path(env)
    return Path.home() / ".config" / "agent-ping" / "config.json"


def load_config() -> Config:
    path = config_path()
    if not path.exists():
        return Config()
    data = json.loads(path.read_text())
    known = {f.name for f in dataclasses.fields(Config)}
    return Config(**{k: v for k, v in data.items() if k in known})


# -------------------------------------------------------------- presence

@dataclass
class Presence:
    locked: bool
    idle_seconds: float
    sitting: bool


def parse_idle(ioreg_text: str) -> float:
    """Seconds since the last keyboard or mouse input, from `ioreg -c IOHIDSystem`."""
    match = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', ioreg_text)
    return int(match.group(1)) / 1e9 if match else 0.0


def parse_locked(ioreg_text: str) -> bool:
    """True if `ioreg -n Root -d1` says the screen is locked."""
    return re.search(r'"CGSSessionScreenIsLocked"\s*=\s*Yes', ioreg_text) is not None


def _ioreg(*args: str) -> str:
    return subprocess.run(["/usr/sbin/ioreg", *args], capture_output=True, text=True, timeout=5).stdout


def read_presence(cfg: Config) -> Presence:
    fake_idle = os.environ.get("AGENT_PING_FAKE_IDLE")
    fake_locked = os.environ.get("AGENT_PING_FAKE_LOCKED")
    idle = float(fake_idle) if fake_idle is not None else parse_idle(_ioreg("-c", "IOHIDSystem"))
    locked = fake_locked == "1" if fake_locked is not None else parse_locked(_ioreg("-n", "Root", "-d1"))
    sitting = bool(cfg.sitting_marker) and Path(cfg.sitting_marker).expanduser().exists()
    return Presence(locked=locked, idle_seconds=idle, sitting=sitting)


def is_away(p: Presence, cfg: Config) -> bool:
    return (p.locked or p.idle_seconds >= cfg.idle_minutes * 60) and not p.sitting


# ----------------------------------------------------------------- rules

def decide(event: str, started: float, now: float, p: Presence, cfg: Config) -> str:
    """"ping", "wait" or "expire" for one wait, by the rules in the design doc."""
    age = now - started
    if age >= cfg.max_hours * 3600:
        return "expire"
    if event in STOPPED and age >= cfg.stopped_window_minutes * 60:
        return "expire"
    if is_away(p, cfg):
        return "ping"
    if event in BLOCKED and age >= cfg.blocked_minutes * 60:
        return "ping"
    return "wait"


# ----------------------------------------------------------------- waits

@dataclass
class Wait:
    key: str
    harness: str
    session: str
    cwd: str
    label: str
    event: str
    started: float
    token: str
    link: str = ""
    status: str = "waiting"  # or "failed": the push for it could not be sent
    tool: str = ""  # for a blocked wait: the tool it waits on, if the harness says


def session_key(harness: str, session: str, cwd: str) -> str:
    ident = session or hashlib.sha1(cwd.encode()).hexdigest()[:12]
    return re.sub(r"[^A-Za-z0-9._-]", "_", f"{harness}-{ident}")


def waits_dir() -> Path:
    return state_dir() / "waits"


def _wait_path(key: str) -> Path:
    return waits_dir() / f"{key}.json"


def write_wait(w: Wait) -> None:
    waits_dir().mkdir(parents=True, exist_ok=True)
    path = _wait_path(w.key)
    draft = path.with_name(path.name + f".{os.getpid()}.tmp")
    draft.write_text(json.dumps(dataclasses.asdict(w)))
    os.replace(draft, path)


def read_wait(key: str):
    try:
        return Wait(**json.loads(_wait_path(key).read_text()))
    except (OSError, ValueError, TypeError):
        return None


def remove_wait(key: str) -> None:
    try:
        _wait_path(key).unlink()
    except FileNotFoundError:
        pass


def all_waits() -> list:
    if not waits_dir().is_dir():
        return []
    found = (read_wait(p.stem) for p in sorted(waits_dir().glob("*.json")))
    return [w for w in found if w is not None]


def log(msg: str) -> None:
    try:
        state_dir().mkdir(parents=True, exist_ok=True)
        with open(state_dir() / "agent-ping.log", "a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except OSError:
        pass  # nowhere to write; the hook must still never fail the agent


# ---------------------------------------------------------------- events

def spawn_waiter(key: str, token: str) -> None:
    subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "waiter", key, token],
        start_new_session=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def handle_event(event, harness, session="", cwd="", label="", link="", tool="", spawn=spawn_waiter) -> None:
    key = session_key(harness, session, cwd)
    if event == "answered":
        # A tool finishing ends a blocked wait only if it is the tool that was
        # blocked: a parallel sibling call doesn't mean he answered.
        wait = read_wait(key) if tool else None
        if wait and wait.event in BLOCKED and wait.tool and wait.tool != tool:
            return
        remove_wait(key)
        return
    if event not in BLOCKED | STOPPED:
        raise ValueError(f"unknown event {event!r}")
    wait = Wait(key=key, harness=harness, session=session, cwd=cwd, label=label,
                event=event, started=time.time(), token=secrets.token_hex(8), link=link, tool=tool)
    write_wait(wait)
    spawn(key, wait.token)


# ---------------------------------------------------------------- waiter

def run_waiter(key, token, cfg, now=time.time, sleep=time.sleep, presence=None, sender=None) -> None:
    presence = presence or read_presence
    sender = sender or send
    while True:
        wait = read_wait(key)
        if wait is None or wait.token != token or wait.status != "waiting":
            return
        try:
            t = now()
            p = presence(cfg)
            verdict = decide(wait.event, wait.started, t, p, cfg)
            if verdict == "expire":
                remove_wait(key)
                return
            if verdict == "ping":
                flush_due(cfg, t, p, sender)
                return
        except Exception as error:  # e.g. ioreg timing out after wake: try again next pass
            log(f"waiter {key}: {error!r}; retrying")
        sleep(cfg.poll_seconds)


def flush_due(cfg, now: float, p: Presence, sender) -> None:
    """Send one push for every wait that is due, then remove them."""
    state_dir().mkdir(parents=True, exist_ok=True)
    with open(state_dir() / "send.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        due = [w for w in all_waits()
               if w.status == "waiting" and decide(w.event, w.started, now, p, cfg) == "ping"]
        if not due:
            return
        title, body, priority, click = format_push(due, now)
        try:
            sender(cfg, title, body, priority, click)
        except Exception as error:  # any failure must be visible, never silent
            log(f"send failed for {', '.join(w.key for w in due)}: {error!r}")
            for w in _unchanged(due):
                write_wait(dataclasses.replace(w, status="failed"))
            return
        log(f"sent: {title} | {body}")
        for w in _unchanged(due):
            remove_wait(w.key)


def _unchanged(waits: list) -> list:
    """The waits whose files still hold the same token: a newer event that
    landed during the send replaced its file and must be left alone."""
    kept = []
    for w in waits:
        current = read_wait(w.key)
        if current is not None and current.token == w.token:
            kept.append(w)
    return kept


# ------------------------------------------------------------------ push

EVENT_WORDS = {"finished": "finished", "failed": "failed",
               "permission": "needs permission", "question": "asked a question"}
HARNESS_NAMES = {"claude-code": "Claude Code", "pi": "Pi", "zed": "Zed"}


def _where(w: Wait) -> str:
    project = os.path.basename(w.cwd.rstrip("/")) or w.cwd or "?"
    return f"{project} · {w.label}" if w.label else project


def format_push(waits: list, now: float) -> tuple:
    """(title, body, priority, click) for one push covering every wait given."""
    def name(w):
        return HARNESS_NAMES.get(w.harness, w.harness)

    def minutes(w):
        return int((now - w.started) // 60)

    priority = max(4 if w.event in BLOCKED else 3 for w in waits)
    links = [w.link for w in waits if w.link]
    click = links[0] if len(links) == 1 else ""
    if len(waits) == 1:
        w = waits[0]
        return (f"{name(w)} · {_where(w)}", f"{EVENT_WORDS[w.event]} · waiting {minutes(w)} min",
                priority, click)
    body = "\n".join(f"{name(w)} · {_where(w)} · {EVENT_WORDS[w.event]} · {minutes(w)} min" for w in waits)
    return (f"{len(waits)} agents waiting", body, priority, click)


def send_ntfy(cfg, title, body, priority, click) -> None:
    """Publish through ntfy's JSON API (UTF-8 safe, unlike headers)."""
    if not cfg.topic:
        raise ValueError("no ntfy topic configured: run `agent_ping.py setup`")
    import urllib.request
    payload = {"topic": cfg.topic, "title": title, "message": body, "priority": priority, "tags": ["robot"]}
    if click:
        payload["click"] = click
    request = urllib.request.Request(cfg.server.rstrip("/") + "/", data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
    import urllib.error
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            if not 200 <= response.status < 300:
                raise OSError(f"ntfy answered {response.status}")
    except urllib.error.HTTPError as error:
        error.close()
        raise OSError(f"ntfy answered {error.code}") from None


SENDERS = {"ntfy": send_ntfy}


def send(cfg, title, body, priority, click) -> None:
    if os.environ.get("AGENT_PING_DRY_RUN") == "1":
        log(f"DRY RUN: {title} | {body}" + (f" | {click}" if click else ""))
        return
    SENDERS[cfg.sender](cfg, title, body, priority, click)


def setup() -> None:
    path = config_path()
    if path.exists():
        print(f"{path} already exists; leaving it alone.")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    cfg = Config(topic="agent-ping-" + secrets.token_urlsafe(24))
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(dataclasses.asdict(cfg), f, indent=2)
        f.write("\n")
    print(f"wrote {path} (mode 600)")
    print(f"In the ntfy app, subscribe to this topic (keep it secret):\n  {cfg.topic}")
    print(f"or open {cfg.server}/{cfg.topic}")


# ----------------------------------------------------------- claude code

CLAUDE_EVENTS = {"Stop": "finished", "StopFailure": "failed", "PermissionRequest": "permission",
                 "UserPromptSubmit": "answered", "PostToolUse": "answered"}


def claude_code_event(payload: dict):
    """Our event for a Claude Code hook payload, or None to ignore it."""
    name = payload.get("hook_event_name")
    if name == "PreToolUse":
        return "question" if payload.get("tool_name") == "AskUserQuestion" else None
    return CLAUDE_EVENTS.get(name)


def is_headless(payload: dict, env) -> bool:
    """True for runs nobody is attending (claude -p, SDK, scheduled tasks).

    Evidence (2026-12-12): a desktop-app session has CLAUDE_CODE_ENTRYPOINT=claude-desktop
    and CLAUDE_CODE_SESSION_ATTENDED=1; SDK/print runs use an sdk-* entrypoint.
    """
    if env.get("CLAUDE_CODE_SESSION_ATTENDED") == "0":
        return True
    return env.get("CLAUDE_CODE_ENTRYPOINT", "").startswith("sdk")


def link_for(harness: str, payload: dict) -> str:
    """A URL that opens this thread on the phone, or "" when none is known."""
    return ""


def claude_code_hook(stdin_text: str, env) -> None:
    payload = json.loads(stdin_text)
    event = claude_code_event(payload)
    if event is None or (event != "answered" and is_headless(payload, env)):
        return
    tool = payload.get("tool_name", "") if payload.get("hook_event_name") in ("PermissionRequest", "PreToolUse", "PostToolUse") else ""
    handle_event(event, "claude-code", payload.get("session_id", ""), payload.get("cwd", ""),
                 link=link_for("claude-code", payload), tool=tool)


# ------------------------------------------------------------------- cli

def _status(cfg) -> None:
    p = read_presence(cfg)
    print(f"locked={p.locked} idle={p.idle_seconds:.0f}s sitting={p.sitting} away={is_away(p, cfg)}")
    for w in all_waits():
        age = (time.time() - w.started) / 60
        print(f"{w.key}  {w.event}  {age:.1f} min  {w.status}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="agent-ping", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    ev = sub.add_parser("event", help="called by a harness hook")
    ev.add_argument("event", choices=sorted(BLOCKED | STOPPED | {"answered"}))
    ev.add_argument("--harness", required=True)
    ev.add_argument("--session", default="")
    ev.add_argument("--cwd", default="")
    ev.add_argument("--label", default="")
    ev.add_argument("--link", default="")
    wt = sub.add_parser("waiter", help="internal: the background waiter")
    wt.add_argument("key")
    wt.add_argument("token")
    sub.add_parser("claude-code", help="Claude Code hook: reads the hook JSON on stdin")
    sub.add_parser("status", help="show presence and open waits")
    sub.add_parser("setup", help="create the config with a new random ntfy topic")
    sub.add_parser("test-push", help="send a test push")
    args = parser.parse_args(argv)

    if args.cmd == "event":
        try:
            handle_event(args.event, args.harness, args.session, args.cwd or os.getcwd(),
                         args.label, args.link)
        except Exception as error:
            log(f"event {args.event} from {args.harness} failed: {error!r}")
        return 0
    if args.cmd == "claude-code":
        try:
            claude_code_hook(sys.stdin.read(), os.environ)
        except Exception as error:
            log(f"claude-code hook failed: {error!r}")
        return 0
    if args.cmd == "waiter":
        try:
            try:
                cfg = load_config()
            except Exception as error:  # still wait; the send will fail and say so
                log(f"config unreadable, using defaults: {error!r}")
                cfg = Config()
            run_waiter(args.key, args.token, cfg)
        except Exception as error:
            log(f"waiter {args.key} crashed: {error!r}")
        return 0
    if args.cmd == "status":
        _status(load_config())
    if args.cmd == "setup":
        setup()
    if args.cmd == "test-push":
        send(load_config(), "agent-ping test", "If you can read this, pushes work.", 3, "")
        print("sent")
    return 0


if __name__ == "__main__":
    sys.exit(main())
