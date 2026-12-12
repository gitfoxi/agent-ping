# agent-ping v1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One script that any agent harness's hooks call when it's Michael's turn; it pings his phone via ntfy if he's away, or if an agent stays blocked on him while he's busy elsewhere.

**Architecture:** `agent_ping.py` records a per-session wait file and starts a detached waiter, then exits. The waiter polls lock/idle state and applies pure decision rules; when pings come due it takes a lock, sends one batched push through a pluggable sender, and removes the waits. Harness recipes (Claude Code installer, Pi extension) map native events onto five events.

**Tech Stack:** Python 3 standard library only (`unittest`, `urllib`, `subprocess`, `fcntl`); macOS `ioreg`; ntfy over HTTPS; a TypeScript Pi extension.

**Spec:** `docs/superpowers/specs/2026-12-12-agent-ping-design.md`

## Global Constraints

- Python 3 standard library only, one file for the script (`agent_ping.py`). Tests use `unittest` (pytest is not installed).
- The hook call returns in well under a second; the waiter is detached (survives the harness exiting).
- The hook call never fails the agent: any error → log it, exit 0.
- The ntfy topic is never in the repo. Config lives outside it, mode 600. No Keychain prompts.
- Send failures are never silent: at least a line in the log.
- Existing hooks (iTerm2 `it2`, Soft Gaze nudges, osascript banner, ask-on-sudo) stay untouched.
- Defaults: N = 3 min idle, M = 5 min blocked-while-present, W = 15 min stopped-wait window, max lifetime 12 h, poll ~5 s. All settings.
- Nothing hard-wires this Mac: paths and the Soft Gaze marker come from config (other machines come later).
- Changing `~/.claude/settings.json` or `~/.pi/agent/extensions/` on the real machine needs Michael's OK at that moment.

## Review Focus

1. **PostToolUse flood:** `answered` fires on every Claude tool call. With no wait for the session it must exit fast and spawn nothing.
2. **Bad input:** empty or malformed stdin JSON, missing config, unwritable state dir. The hook exits 0 and logs; it never blocks or errors the agent.
3. **Rapid re-fire:** two events for one session within a second. The first waiter exits without pinging; exactly one push at most.
4. **ntfy down / HTTP error:** logged with the reason, the waiter exits cleanly, and the wait is kept as `failed` in the status output (not silently dropped).
5. **Mac slept for hours:** a waiter waking long after the stop. A stopped wait past W expires without pinging; a blocked wait past 12 h expires; a blocked wait under 12 h with him away pings.

Each line has a test in the task that owns the code (marked "RF1".."RF5").

---

## File Structure

| File | Responsibility |
|------|----------------|
| `agent_ping.py` | Config, presence, decision rules, wait files, CLI, waiter, push formatting, senders |
| `tests/test_rules.py` | Presence parsing and `decide` (pure) |
| `tests/test_waits.py` | Event CLI, wait files, waiter loop, batching |
| `tests/test_push.py` | Formatting and the ntfy sender |
| `recipes/claude-code/install.py` | Adds/removes agent-ping's hooks in Claude Code settings |
| `recipes/claude-code/README.md` | Event mapping, how to install/remove |
| `tests/test_claude_install.py` | Installer and Claude stdin mapping |
| `recipes/pi/agent-ping.ts` | Pi extension calling the script |
| `recipes/pi/README.md`, `recipes/zed/README.md` | Recipes |
| `AGENTS.md` | Guide for wiring a new harness |
| `README.md` | Install, setup, usage, settings |

Run all tests with: `python3 -m unittest discover -s tests -v`

---

### Task 1: Config, presence and decision rules

**Files:**
- Create: `agent_ping.py`, `tests/test_rules.py`

**Interfaces:**
- Produces:
  - `HOME_ENV = "AGENT_PING_HOME"`; `state_dir() -> pathlib.Path` = `$AGENT_PING_HOME` or `~/Library/Application Support/agent-ping`.
  - `@dataclass Config: topic: str = ""; server: str = "https://ntfy.sh"; sender: str = "ntfy"; idle_minutes: float = 3; blocked_minutes: float = 5; stopped_window_minutes: float = 15; max_hours: float = 12; poll_seconds: float = 5; sitting_marker: str = ""`
  - `config_path() -> Path` = `$AGENT_PING_CONFIG` or `~/.config/agent-ping/config.json`; `load_config() -> Config` (missing file → defaults; unknown keys ignored).
  - `@dataclass Presence: locked: bool; idle_seconds: float; sitting: bool`
  - `parse_idle(ioreg_text: str) -> float`, `parse_locked(ioreg_text: str) -> bool`
  - `read_presence(cfg: Config) -> Presence`: runs `ioreg -c IOHIDSystem` and `ioreg -n Root -d1`; `sitting` = `cfg.sitting_marker` non-empty and the file exists. Env overrides for tests: `AGENT_PING_FAKE_IDLE` (seconds), `AGENT_PING_FAKE_LOCKED` ("1"/"0").
  - `is_away(p: Presence, cfg: Config) -> bool` = `(p.locked or p.idle_seconds >= idle_minutes*60) and not p.sitting`
  - `BLOCKED = {"permission", "question"}`, `STOPPED = {"finished", "failed"}`
  - `decide(event: str, started: float, now: float, p: Presence, cfg: Config) -> str` returning `"ping"`, `"wait"` or `"expire"`.

- [ ] **Step 1: Write failing tests** in `tests/test_rules.py`:
  - `parse_idle` on a captured line `"HIDIdleTime" = 4500000000` → `4.5`; on text without it → `0.0`.
  - `parse_locked` true when text contains `"CGSSessionScreenIsLocked"=Yes`, false otherwise.
  - `is_away`: idle 179 s → False; idle 180 s → True; locked with idle 0 → True; idle 999 s but sitting → False.
  - `decide` table (cfg defaults, `t0 = 1000`):
    - finished, present, now = t0+60 → `"wait"`
    - finished, away, now = t0+60 → `"ping"`
    - finished, present, now = t0+15*60 → `"expire"`
    - finished, away, now = t0+15*60+1 → `"expire"` (RF5: window closed even if away)
    - permission, present, now = t0+5*60-1 → `"wait"`; now = t0+5*60 → `"ping"`
    - question, away, now = t0+10 → `"ping"`
    - permission, away, now = t0+11*3600 → `"ping"` (RF5)
    - permission, any, now = t0+12*3600 → `"expire"` (RF5)
  - `load_config` with `AGENT_PING_CONFIG` pointing at a missing file → `Config()`; at `{"topic":"x","idle_minutes":1,"bogus":2}` → topic "x", idle 1.

- [ ] **Step 2:** Run `python3 -m unittest tests.test_rules -v` → fails (no module).
- [ ] **Step 3:** Implement the interfaces above in `agent_ping.py` (shebang `#!/usr/bin/env python3`, executable). Expiry is checked before ping: stopped expires at `now - started >= W`, any event at `>= max_hours`.
- [ ] **Step 4:** Run tests → pass. Also `python3 -c "import agent_ping as a; print(a.read_presence(a.Config()))"` prints a plausible idle value.
- [ ] **Step 5:** Commit: `feat: presence and decision rules`.

---

### Task 2: Events, wait files, waiter and batching

**Files:**
- Modify: `agent_ping.py`
- Create: `tests/test_waits.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `@dataclass Wait: key: str; harness: str; session: str; cwd: str; label: str; event: str; started: float; token: str; link: str = ""; status: str = "waiting"` (status `"waiting"` or `"failed"`).
  - `session_key(harness: str, session: str, cwd: str) -> str`: `f"{harness}-{session}"`, or `f"{harness}-{sha1(cwd)[:12]}"` when session is empty; characters outside `[A-Za-z0-9._-]` become `_`.
  - `waits_dir() -> Path` = `state_dir()/"waits"`; `write_wait(w)` (atomic: temp + `os.replace`), `read_wait(key) -> Wait | None`, `remove_wait(key)`, `all_waits() -> list[Wait]`.
  - `log(msg: str)`: appends a timestamped line to `state_dir()/"agent-ping.log"`.
  - `handle_event(event, harness, session="", cwd="", label="", link="", spawn=spawn_waiter) -> None`: `answered` → remove that session's wait if present, spawn nothing (RF1). Others → write a new Wait with a fresh `secrets.token_hex(8)` token, then `spawn(key, token)`.
  - `spawn_waiter(key: str, token: str) -> None`: `subprocess.Popen([sys.executable, __file__, "waiter", key, token], start_new_session=True, stdin/stdout/stderr=DEVNULL)`.
  - `run_waiter(key, token, cfg, now=time.time, sleep=time.sleep, presence=read_presence, sender=send) -> None`: loop. Each pass: if the wait is gone or its token differs → return (RF3). `decide(...)`: `"expire"` → remove and return; `"wait"` → sleep `poll_seconds`; `"ping"` → `flush_due(...)` and return.
  - `flush_due(cfg, now, presence, sender) -> None`: holds an `fcntl.flock` on `state_dir()/"send.lock"`, collects every `waiting` wait whose `decide` is `"ping"`, sends them as one push (`format_push`, Task 3), then removes them. If sending raises: log the error and mark those waits `status="failed"` (RF4).
  - CLI (`main(argv)`): `agent_ping.py event <event> --harness H [--session S] [--cwd C] [--label L] [--link URL]`; `agent_ping.py waiter <key> <token>`; `agent_ping.py status` (prints presence and each wait: key, event, age, status). `event` wraps everything in try/except → log, exit 0 (RF2).
  - Dry run: env `AGENT_PING_DRY_RUN=1` → `send` logs `"DRY RUN: <title> | <body>"` instead of sending.

- [ ] **Step 1: Write failing tests** in `tests/test_waits.py` (each test sets `AGENT_PING_HOME` to a temp dir):
  - `test_answered_without_wait_spawns_nothing` (RF1): `handle_event("answered", "claude-code", "s1", spawn=fake)` → fake never called, no files.
  - `test_event_writes_wait_and_spawns`: `finished` → `read_wait` has event finished, and fake got `(key, token)` that matches the file.
  - `test_refire_replaces_token` (RF3): two `finished` events for s1 → `run_waiter` with the first token returns without calling sender (fake presence away).
  - `test_waiter_pings_when_away`: fake clock, presence away → sender called once, wait file removed.
  - `test_waiter_expires_stopped_when_present`: clock advanced by 15 min with presence present → sender never called, file removed.
  - `test_batch_sends_one_push`: three waits all due → one sender call naming all three.
  - `test_send_failure_marks_failed_and_logs` (RF4): sender raises `OSError("down")` → wait status `"failed"`, log contains `down`.
  - `test_event_cli_never_fails` (RF2): `main(["event","finished","--harness","x"])` with `AGENT_PING_HOME` pointing at a non-writable path → returns 0.
  - `session_key("pi", "", "/a/b")` is stable across calls and differs for `/a/c`; `session_key("x","a/b","")` → `"x-a_b"`.
- [ ] **Step 2:** Run `python3 -m unittest tests.test_waits -v` → fails.
- [ ] **Step 3:** Implement the interfaces above. `send`/`format_push` may be stubs here that Task 3 completes; tests inject `sender`.
- [ ] **Step 4:** Run all tests → pass. Manual check: `AGENT_PING_DRY_RUN=1 AGENT_PING_FAKE_IDLE=999 ./agent_ping.py event question --harness test --cwd $PWD`, wait ~6 s, the log has a DRY RUN line, and `./agent_ping.py status` shows no waits. Time the `event` call: under 0.2 s.
- [ ] **Step 5:** Commit: `feat: wait files, detached waiter, batching`.

---

### Task 3: Push text, ntfy sender, setup

**Files:**
- Modify: `agent_ping.py`, `README.md`
- Create: `tests/test_push.py`

**Interfaces:**
- Consumes: `Wait`, `Config`.
- Produces:
  - `EVENT_WORDS = {"finished": "finished", "failed": "failed", "permission": "needs permission", "question": "asked a question"}`
  - `format_push(waits: list[Wait], now: float) -> tuple[str, str, int, str]` → `(title, body, priority, click)`.
    - One wait: title `"{Harness} · {project}"` where project = cwd basename (or label if set: `"{project} · {label}"`); body `"{words} · waiting {n} min"`; priority 4 if blocked, 3 if stopped; click = `wait.link`.
    - Several: title `"{n} agents waiting"`; body one line per wait `"{Harness} · {project} · {words} · {n} min"`; priority = max; click = the link only if exactly one wait has one, else "".
    - Harness display names: `{"claude-code": "Claude Code", "pi": "Pi", "zed": "Zed"}`, otherwise the raw name.
  - `send_ntfy(cfg, title, body, priority, click) -> None`: POST body to `f"{cfg.server}/{cfg.topic}"` with headers `Title`, `Priority`, `Tags: robot`, and `Click` when set; 10 s timeout; raises on a non-2xx status or an empty topic. Non-ASCII titles: use ntfy's `Title` header, RFC 2047-encoded when not ASCII (the `·` separator needs it).
  - `SENDERS = {"ntfy": send_ntfy}`; `send(cfg, title, body, priority, click)` dispatches on `cfg.sender` (dry run handled here).
  - CLI: `agent_ping.py setup` writes the config (if absent) with `topic = "agent-ping-" + secrets.token_urlsafe(24)`, mode 600, and prints the topic and the ntfy subscribe URL **only to the terminal**. `agent_ping.py test-push` sends `"agent-ping test"`.

- [ ] **Step 1: Write failing tests** in `tests/test_push.py`:
  - One question wait, cwd `/x/soft-gaze`, harness `pi`, started 5 min ago → `("Pi · soft-gaze", "asked a question · waiting 5 min", 4, "")`.
  - Three waits (one blocked) → title `"3 agents waiting"`, 3 body lines, priority 4.
  - `send_ntfy` against a local `http.server` on a free port: the request path is `/<topic>`, the `Priority` and `Click` headers are present, the body matches; a 500 reply → raises.
  - `send_ntfy` with an empty topic → raises `ValueError`.
- [ ] **Step 2:** Run → fails.
- [ ] **Step 3:** Implement. Replace the Task 2 stubs.
- [ ] **Step 4:** Run all tests → pass.
- [ ] **Step 5:** Update `README.md`: what it does, `setup`, `test-push`, `status`, settings table with defaults, where the log and state live. Commit: `feat: ntfy sender, push text, setup`.

---

### Task 4: Claude Code recipe

**Files:**
- Modify: `agent_ping.py`
- Create: `recipes/claude-code/install.py`, `recipes/claude-code/README.md`, `tests/test_claude_install.py`

**Interfaces:**
- Consumes: `handle_event`, `main`.
- Produces:
  - CLI: `agent_ping.py claude-code` reads hook JSON from stdin and maps `hook_event_name`: `Stop`→finished, `StopFailure`→failed, `PermissionRequest`→permission, `PreToolUse` with `tool_name == "AskUserQuestion"`→question, `UserPromptSubmit`/`PostToolUse`→answered. Uses `session_id`, `cwd`. Anything else → no-op. Never fails (RF2).
  - `is_headless(payload: dict, env: dict) -> bool`, decided by Step 1's evidence.
  - `install.py install|remove [--settings PATH]`, modelled on `~/projects/soft-gaze/scripts/hooks.py` (same strip/merge logic, backup, draft + `os.replace`, invalid JSON left alone). Mark `# agent-ping`. Command: `"<abs path to agent_ping.py>" claude-code # agent-ping`. Events: `Stop`, `StopFailure`, `PermissionRequest`, `PreToolUse` (matcher `AskUserQuestion`), `UserPromptSubmit`, `PostToolUse`.

- [ ] **Step 1: Find the headless signal.** Install a temporary capture hook into a **scratch** settings file (`claude --settings <scratch.json>`), not `~/.claude/settings.json`. It dumps stdin and `env | grep -i claude` to the scratch dir. Run one interactive session and one `claude -p "say hi"`. Pick the distinguishing field (e.g. `CLAUDE_CODE_ENTRYPOINT`) and write the evidence into `recipes/claude-code/README.md`. If nothing distinguishes them, `is_headless` returns False and the README says so. Also note whether any field reveals Remote Control or a session label (used in Task 6).
- [ ] **Step 2: Write failing tests:** the mapping table (one assert per hook name, plus a `PreToolUse` for `Bash` → no-op); malformed stdin → exit 0, logged; `is_headless` on the captured examples; installer install→remove on a temp settings file that already has the Soft Gaze and it2 entries → the result equals the original; install twice → no duplicates.
- [ ] **Step 3:** Run → fails. **Step 4:** Implement; if Step 1 found where `claude-session-label.zsh`'s label ends up, pass it as `label` (with a test), otherwise leave it empty. **Step 5:** Run all tests → pass.
- [ ] **Step 6:** Commit: `feat: Claude Code recipe and installer`.
- [ ] **Step 7:** Ask Michael before running `recipes/claude-code/install.py install` on his real settings. After the OK: install, then run `./agent_ping.py status` during a session and check that a wait appears on Stop and clears on the next prompt.

---

### Task 5: Pi and Zed recipes, wiring guide

**Files:**
- Create: `recipes/pi/agent-ping.ts`, `recipes/pi/README.md`, `recipes/zed/README.md`, `AGENTS.md`

**Interfaces:**
- Consumes: CLI `agent_ping.py event <event> --harness pi --session <id> --cwd <cwd>`.

- [ ] **Step 1: Verify Pi's events.** Read Pi's extension docs/types under `~/.pi/agent` (and an existing extension such as `~/.pi/agent/extensions/heeler-session.js`) to confirm: `agent_end` → finished (and how an errored turn shows up → failed), `input` → answered, and what `ui_prompt_start`/`ui_prompt_end` mean (question/permission → and their answered). Record the findings in `recipes/pi/README.md`.
- [ ] **Step 2:** Write `recipes/pi/agent-ping.ts`: Node built-ins only; `execFile` the script with the path from `AGENT_PING` env or `~/projects/agent-ping/agent_ping.py`; fire-and-forget (`.unref()`), never throws into Pi.
- [ ] **Step 3:** Test with a scratch copy: run Pi with the extension loaded via its CLI flag if it has one (otherwise ask Michael before copying into `~/.pi/agent/extensions/`). Under `AGENT_PING_DRY_RUN=1 AGENT_PING_FAKE_IDLE=999`, one prompt → a DRY RUN line naming `Pi`.
- [ ] **Step 4: Zed.** Find out whether Zed's own agent offers hooks or any "turn ended" signal (Zed docs, settings schema). Write `recipes/zed/README.md` with the answer; if there's none, say so and note that Claude Code run inside Zed uses Claude Code's hooks.
- [ ] **Step 5:** Write `AGENTS.md`: how to wire a new harness (map its events onto the five, pass harness/session/cwd, how a harness without "answered" gets the away rule only, test with dry run + fake idle, add a `recipes/<harness>/README.md`). Link it from `README.md`.
- [ ] **Step 6:** Commit: `feat: Pi and Zed recipes, wiring guide`.

---

### Task 6: Links that open the thread (nice to have)

**Files:**
- Modify: `agent_ping.py`, recipe READMEs

**Interfaces:**
- Produces: `link_for(harness: str, payload: dict) -> str` (empty when unknown), used by `agent_ping.py claude-code` and passed through `--link` by other recipes.

- [ ] **Step 1:** Using Task 4 Step 1's captures and Claude Code's docs, find out whether a hook can learn that a session is under Remote Control and its claude.ai URL. Record the answer in `recipes/claude-code/README.md`.
- [ ] **Step 2:** Find out whether Heeler has a URL scheme or universal link to a session (its extension source and app docs). Record the answer in `recipes/pi/README.md`.
- [ ] **Step 3:** For each that exists: a test that `link_for` builds the expected URL from a captured payload, then implement it. For each that doesn't: no code, and the README says why.
- [ ] **Step 4:** Commit: `feat: thread links where available` (or `docs: thread links not available yet`). Add anything left over as a TODO.md item.

---

### Task 7: Live check with Michael

- [ ] **Step 1:** Michael runs `./agent_ping.py setup` in his terminal, subscribes the ntfy iOS app to the printed topic, and runs `./agent_ping.py test-push` → the push arrives on the phone.
- [ ] **Step 2:** The disaster scenario: start a short Claude Code task, step away from the Mac → push within ~3 min of the stop, naming the session.
- [ ] **Step 3:** Blocked while present: trigger a permission prompt in one thread, keep working in another → push at ~5 min.
- [ ] **Step 4:** Update TODO.md: remove "Implement v1"; add v2 items (servers; "finished" may not mean done; Soft Gaze sitting marker in soft-gaze; Codex/Copilot recipes; other machines). Commit.
