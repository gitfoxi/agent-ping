#!/usr/bin/env python3
"""agent-ping: tell Michael's phone when an agent is waiting on him.

A harness's hook runs `agent_ping.py event <event> ...` (or a recipe
subcommand such as `claude-code`). The script records a wait for that
session, starts a detached waiter, and exits at once. The waiter watches
whether he is away (screen locked or idle) and pings through ntfy.

Design: docs/superpowers/specs/2026-12-12-agent-ping-design.md
"""
import dataclasses
import json
import os
import re
import subprocess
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
