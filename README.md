# agent-ping

When an agent needs you and you've stepped away, your phone gets a push.

Any agent harness's hooks call one script, `agent_ping.py`. It records that
the agent is waiting on you, starts a small background waiter and returns at
once. The waiter pings your phone through [ntfy](https://ntfy.sh) when:

- **you're away** (screen locked, or no keyboard/mouse input for 3 min) and
  an agent is waiting on you, or
- **you're here but busy elsewhere** and an agent has been blocked on a
  permission request or a question for 5 min.

A finished turn pings only if you go away within 15 min of it, so threads
you left alone on purpose don't all go off when you lock the Mac. Pings that
come due together arrive as one push. Design and reasons:
`docs/superpowers/specs/2026-12-12-agent-ping-design.md`.

## How it differs from other notifiers

Plenty of tools ping you when a coding agent needs you (code-notify,
anotifier, claude-code-ntfy, BlackFlare, many hook snippets). As of
December 2026 none we found does these together:

- **Pings only when you're away**: screen locked or idle for a few minutes,
  not on every finished turn while you sit there.
- **Notices an agent blocked in another thread**: if a permission request
  or question sits unanswered for 5 min while you work elsewhere, it pings
  anyway.
- **One script for any harness**: Claude Code and Pi recipes included;
  `AGENTS.md` tells an agent how to wire in another one.
- **One push for several agents** waiting at once, and nothing running in
  the background when no agent waits.

It is macOS-only for now (it reads idle and lock state from `ioreg`).

## Setup

```bash
./agent_ping.py setup        # writes ~/.config/agent-ping/config.json (mode 600) with a random topic
```

Subscribe to the printed topic in the ntfy iOS app. The topic is a password:
keep it out of repos and chats. Then `./agent_ping.py test-push`.

Then wire up each harness: see `recipes/` and, for a harness with no recipe
yet, `AGENTS.md`.

## Commands

| Command | What it does |
|---------|--------------|
| `event <finished\|failed\|permission\|question\|answered> --harness H [--session S] [--cwd C] [--label L] [--link URL]` | Called by hooks. Never fails the agent. |
| `status` | Shows presence and open waits. |
| `setup` | Creates the config if missing. |
| `test-push` | Sends a test push. |

## Settings (`~/.config/agent-ping/config.json`)

| Key | Default | Meaning |
|-----|---------|---------|
| `topic` | (set by `setup`) | ntfy topic |
| `server` | `https://ntfy.sh` | ntfy server |
| `sender` | `ntfy` | which sender to use |
| `idle_minutes` | 3 | idle this long = away |
| `blocked_minutes` | 5 | ping for a blocked agent after this, even if you're here |
| `stopped_window_minutes` | 15 | a finished/failed turn pings only within this window |
| `max_hours` | 12 | a wait never lasts longer |
| `poll_seconds` | 5 | how often the waiter checks |
| `sitting_marker` | `""` | a file whose presence means "present" (Soft Gaze sittings) |

## Where things live

- Waits and log: `~/Library/Application Support/agent-ping/` (`waits/`,
  `agent-ping.log`). Every push and every failure to send is logged.
- Environment overrides: `AGENT_PING_HOME`, `AGENT_PING_CONFIG`; for
  testing, `AGENT_PING_DRY_RUN=1` (log instead of send),
  `AGENT_PING_FAKE_IDLE=<seconds>`, `AGENT_PING_FAKE_LOCKED=1`.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Decisions

- **2026-12-12: one script for every harness.** Each harness only gets a
  short hook recipe that calls it.
- **2026-12-12: ntfy first, behind a pluggable sender.** ntfy fits a
  one-way ping with the least setup per machine (one HTTPS POST, no
  account). Sending lives in its own small function so another channel,
  such as the Telegram bot already in the Keychain, can be added later.
  Two-way replies (answering an agent from the phone) would be the reason
  to add Telegram, and may be a project of its own.
- **2026-12-12: short-lived waiters, no background service.** Nothing runs
  when no agent waits, so nothing can be dead when one does.

## License

MIT
