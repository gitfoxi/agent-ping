# agent-ping design

2026-12-12. Approved by Michael 2026-12-12. Approach: A (one script, short-lived waiters).

## Why

Michael runs agents in several harnesses (Claude Code, Pi, Zed's agent;
Codex CLI and Copilot CLI at work) and keeps trying more. Each time he has
wired up "tell me when it's my turn" from scratch. agent-ping is built once;
a new harness costs a hook line or two plus a short recipe.

The failure it exists to prevent: he starts something he expects to run for
an hour, walks away, and comes back an hour later to find it stopped after
40 seconds, waiting on him.

## Goals

- When an agent on the Mac needs him and he is away, his phone gets an ntfy
  push within a few minutes.
- When he is at the Mac but an agent in another thread or harness is blocked
  on him (permission or question), he gets a push after a few minutes.
- Each push says which agent: harness, project folder, session label if any,
  what happened, how long it has waited.
- Adding a harness is a recipe, and an agent can follow the guide to wire one
  up by itself.
- Where it can, tapping the push opens that very thread on the phone (see
  "Open the thread").

## Non-goals (v1)

- **Other machines (work Macs, his other computers).** Not built for now,
  but keep it open: the script must not hard-wire this Mac's layout (Soft
  Gaze marker and paths come from config; each machine gets its own config
  and may get its own topic). Codex CLI and Copilot CLI recipes come then.
- **Agents not on the Mac** (servers, remote tmux). Open problem; may be
  more hassle than it's worth while he mostly works on the Mac. Prior art if
  revisited: Soft Gaze's one ssh connection per watched machine.
- **Pings for "finished" while present.** "Finished" may mean the agent
  thinks it's done while he has follow-ups in mind. Be mindful of it in v2;
  no rule for it now.
- **Replying to agents from the phone.** That would be the reason to add a
  Telegram sender later, maybe as its own project.
- Replacing Claude Code's own UI for switching between its threads.

## Anti-goals

- A ping that silently never arrives because something wasn't running.
  (This is why there is no long-lived service.)
- Pinging so often (every finished turn at the desk) that he learns to
  ignore pings.
- Slowing an agent down: the hook must return immediately.
- Hidden machinery: state is plain files he can `ls` and `cat`.

## Approaches considered

- **A. One script with short-lived waiters (picked).** Hook runs the script,
  which records the wait, starts a detached waiter, and exits. Nothing runs
  when nothing waits; nothing to install beyond hook lines.
- **B. Always-on launchd service.** Central state and a natural home for v2,
  but must be installed and kept alive, and fails silently when dead.
- **C. Build into Soft Gaze.** Fast path to servers, but mixes two purposes
  and breaks the one-script-for-every-harness decision.

## Behaviour

### Events

The script is called as `agent-ping <event>` with hook context:

| event      | meaning                                   |
|------------|-------------------------------------------|
| `finished` | agent ended its turn normally             |
| `failed`   | agent's turn ended in an error            |
| `permission` | agent waits for a permission decision   |
| `question` | agent asked him a question                |
| `answered` | he responded (prompt submitted, permission given, question answered) |

`permission` and `question` are **blocked** events; `finished` and `failed`
are **stopped** events. All four start a wait; `answered` ends it.

### Session identity

Each wait belongs to a session key: harness name + the harness's session id
(or, if it has none, harness + working directory). A new event for the same
session replaces that session's existing wait (one ping per stop, not two).

### Away and present

- **Locked:** `CGSSessionScreenIsLocked` present in `ioreg -n Root -d1`.
- **Idle seconds:** `HIDIdleTime` from `ioreg -c IOHIDSystem`.
- **Sitting:** a Soft Gaze "sitting" marker file exists (the marker is a
  later, small change in soft-gaze; agent-ping just checks the path).
  A sitting counts as present no matter how idle.
- **Away** = locked, or idle >= N, and not sitting.

### Rules (the waiter)

Every few seconds, while the session's wait file still exists and is still
the one this waiter was started for:

1. If away → ping (any event).
2. Else if the event is blocked and the wait is >= M minutes old → ping.
3. Else keep waiting.

The waiter exits after pinging, when the wait file is removed or replaced,
or when its window closes:

- **Stopped** waits (finished, failed) close after **W = 15 min**. They
  catch "hit return and walked away"; they must not pile up and all fire
  when he locks the Mac to go home after leaving threads alone on purpose.
- **Blocked** waits stay open up to a maximum lifetime (12 h), since the
  agent really is stuck on him.

A stopped event while he stays present never pings. Each wait pings at most
once. Pings that come due together are sent as one push
("3 agents waiting: ..."). Michael's call: these rules are a first guess to
learn from; adjust if they turn out annoying.

Defaults: **N = 3 min** idle, **M = 5 min** unanswered while present,
**W = 15 min** stopped-wait window, check every ~5 s. All are settings.

Harnesses with no "answered" event get only the away rule (no rule 2), since
without it a blocked wait can't be told apart from one he already handled.

### The push

Sent with one HTTPS POST to ntfy. Title/body like
`Pi · soft-gaze · asked a question · waiting 5 min`. Blocked events may use a
higher ntfy priority than stopped ones (builder's call on exact levels).

### Open the thread

Where the harness offers a link to the thread, the push carries it as
ntfy's click action, so tapping it opens that thread on the phone:

- **Claude Code with Remote Control on:** the session's claude.ai link,
  which should open the Claude iOS app. Unverified: whether the hook input
  or anything on disk tells the script the session is under Remote Control
  and what its URL is. Find out; if nothing does, no link.
- **Herdr/Heeler** (Heeler on the iPhone; its Pi extension is already in
  `~/.pi/agent/extensions/heeler-session.js`): if Heeler has a URL scheme
  or universal link to a session, use it. Unverified.

Links come from a per-harness lookup that may return nothing; a push
without a link is fine. Nice to have, not required for v1 to ship.

### Sending

Sending lives in one small function (`send(title, body, priority)`) so
another channel can be added later without touching the rules.

## Constraints

- macOS, his Mac. Python 3 standard library only, one file.
- The hook call returns in well under a second; the waiter is detached
  (survives the harness exiting).
- The ntfy topic is effectively a password: never in the repo. A local
  config file outside the repo, readable only by him. No Keychain prompts.
- If sending fails, it must not fail silently: log it where he can see it
  (log file at least).
- **Builder's calls already made** (by Claude, not Michael):
  - Claude Code has no single "answered" event. Any sign the session's
    agent is running again ends its wait: `UserPromptSubmit`, and
    `PostToolUse` (or any next tool call) in that session, which covers an
    approved permission or an answered `AskUserQuestion`. Otherwise an
    approved long build would send a false ping after M.
  - Non-interactive Claude Code runs (`claude -p`, scheduled tasks) are
    skipped where detectable. Desktop-app and terminal sessions count.
    Subagents fire `SubagentStop`, which isn't hooked.
- Existing hooks (iTerm2 `it2`, Soft Gaze nudges, the osascript banner,
  ask-on-sudo) stay untouched.

## Deliverables

1. The script (`agent-ping`) with events above, state files, waiter, ntfy
   sender, config, log.
2. Harness recipes, starting with:
   - **Claude Code:** `Stop` → finished, `StopFailure` → failed,
     `PermissionRequest` → permission, `PreToolUse` matcher
     `AskUserQuestion` → question, `UserPromptSubmit` and `PostToolUse` →
     answered. Hook JSON
     on stdin carries `session_id` and `cwd`. An installer modelled on
     `~/projects/soft-gaze/scripts/hooks.py` (backs up settings, marks its
     own entries, removes cleanly).
   - **Pi:** a tiny extension in `~/.pi/agent/extensions/` calling the
     script. Pi's extension API has `agent_end` (finished), `input`
     (answered), and `ui_prompt_start` / `ui_prompt_end` (likely question /
     permission; verify).
   - **Zed's agent:** unverified whether it has hooks at all. Find out; if
     not, record that in the recipe. (Claude Code run inside Zed uses
     Claude Code's own hooks.)
3. A guide (AGENTS.md-style, maybe a skill) so any agent can wire a new
   harness: map its events onto the five above, pass harness name, session
   id and cwd, test with a dry run.
4. A one-time setup: generate a long random ntfy topic, write the config,
   subscribe on the phone.

## Left to the builder

- Exact CLI for passing context (stdin JSON vs flags; likely both: flags for
  harness/session/cwd, Claude Code JSON read from stdin).
- State file location and format (proposal: `~/Library/Application
  Support/agent-ping/waits/<session-key>`), log location, config format.
- How the waiter detaches and how replacement is detected (e.g. a token in
  the wait file).
- Session label lookup for Claude Code (`claude-session-label.zsh` sets one;
  find where it ends up).
- A dry-run / test mode that prints the decision instead of sending, and
  fake idle/lock inputs so the rules can be tested without walking away.
