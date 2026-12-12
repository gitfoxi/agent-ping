# Handoff: from soft-gaze, 2026-12-12

## What
A notifier for agent harnesses. When an agent finishes its turn, needs
permission, or asks a question, the harness's hook calls one script. The
script decides whether Michael is probably away; if so it sends an ntfy push.

## Why
He uses many harnesses (Claude Code, Pi, Zed agent; Codex CLI and Copilot
CLI at work) and will try more. He has built this once per harness, a
separate battle each time. Goal: build it once and make adding a harness easy.

## Deliverables (as discussed, not yet designed)
- The deciding-and-sending script, harness-neutral.
- Per-harness recipes: what hook event to use and the one line that calls it.
- An AGENTS.md-style guide (maybe a skill) so any agent can wire a new
  harness in by itself.

## What we found
- Soft Gaze already has Claude Code hooks: Stop, StopFailure,
  PermissionRequest, PreToolUse matching AskUserQuestion. Each touches
  `~/Library/Application Support/SoftGaze/nudge`. See
  `~/projects/soft-gaze/scripts/hooks.py` for a settings.json installer that
  backs up first and marks its own entries for clean removal — a pattern to reuse.
- `~/.claude/settings.json` also has a Notification hook with an osascript
  banner, and iTerm2's `it2 handle-agent-hook` on most events.
- No ntfy setup on the Mac yet. The old iOS topic (`claudecode-34…`) is
  truncated in the app; plan is a new long random topic. A topic name is
  effectively a password, so keep it out of the repo.

## Open questions
- What counts as "away": screen locked, idle for N minutes, the agent's
  window not in front? Earlier leaning: lock or idle only.
- Soft Gaze conflict: during a sitting he's present but idle. Soft Gaze
  should leave a "sitting" marker the notifier treats as present (a small
  change in soft-gaze, after this exists).
- Agents in a terminal, in tmux, possibly on a server, know least about
  whether he's at the Mac. A Mac-to-server presence channel is possible but
  likely premature. Start with: on a server, always notify (or notify when
  no tmux client is attached / attached client idle), and revisit after a
  proof of concept. Soft Gaze already keeps one ssh connection per watched
  machine — prior art if a channel is ever wanted.
