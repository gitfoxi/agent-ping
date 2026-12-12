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


def handle_event(event, harness, session="", cwd="", label="", link="", spawn=spawn_waiter) -> None:
    key = session_key(harness, session, cwd)
    if event == "answered":
        remove_wait(key)
        return
    if event not in BLOCKED | STOPPED:
        raise ValueError(f"unknown event {event!r}")
    wait = Wait(key=key, harness=harness, session=session, cwd=cwd, label=label,
                event=event, started=time.time(), token=secrets.token_hex(8), link=link)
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
        t = now()
        p = presence(cfg)
        verdict = decide(wait.event, wait.started, t, p, cfg)
        if verdict == "expire":
            remove_wait(key)
            return
        if verdict == "ping":
            flush_due(cfg, t, p, sender)
            return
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
            for w in due:
                write_wait(dataclasses.replace(w, status="failed"))
            return
        log(f"sent: {title} | {body}")
        for w in due:
            remove_wait(w.key)


# ------------------------------------------------------------------ push

def format_push(waits: list, now: float) -> tuple:
    body = "\n".join(f"{w.harness} {w.cwd} {w.event}" for w in waits)
    return (f"{len(waits)} agents waiting", body, 3, "")


def send(cfg, title, body, priority, click) -> None:
    if os.environ.get("AGENT_PING_DRY_RUN") == "1":
        log(f"DRY RUN: {title} | {body}")
        return
    raise NotImplementedError("ntfy sender comes in task 3")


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
    sub.add_parser("status", help="show presence and open waits")
    args = parser.parse_args(argv)

    if args.cmd == "event":
        try:
            handle_event(args.event, args.harness, args.session, args.cwd or os.getcwd(),
                         args.label, args.link)
        except Exception as error:
            log(f"event {args.event} from {args.harness} failed: {error!r}")
        return 0
    if args.cmd == "waiter":
        try:
            run_waiter(args.key, args.token, load_config())
        except Exception as error:
            log(f"waiter {args.key} crashed: {error!r}")
        return 0
    if args.cmd == "status":
        _status(load_config())
    return 0


if __name__ == "__main__":
    sys.exit(main())
