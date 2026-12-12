# Claude Code recipe

```bash
recipes/claude-code/install.py install     # adds hooks to ~/.claude/settings.json (backs it up first)
recipes/claude-code/install.py remove      # removes only agent-ping's entries
```

Every hook runs `"<repo>/agent_ping.py" claude-code # agent-ping`, which
reads the hook JSON on stdin (`hook_event_name`, `session_id`, `cwd`,
`tool_name`).

| Claude Code hook | agent-ping event |
|------------------|------------------|
| `Stop` | finished |
| `StopFailure` | failed |
| `PermissionRequest` | permission |
| `PreToolUse` (matcher `AskUserQuestion`) | question |
| `UserPromptSubmit` | answered |
| `PostToolUse` | answered |

Claude Code has no single "you answered" event. Approving a permission or
answering `AskUserQuestion` doesn't fire `UserPromptSubmit`, so a
`PostToolUse` also ends the session's wait: any tool for a finished turn,
but for a permission or question only the tool it was waiting on, so a
parallel sibling call finishing doesn't count as an answer.
With no wait open that costs one file check (~50 ms).

## Unattended runs

`claude -p`, SDK runs and scheduled tasks are skipped (except `answered`).
Evidence from a desktop-app session on 2026-12-12: the hook's environment
has `CLAUDE_CODE_ENTRYPOINT=claude-desktop` and
`CLAUDE_CODE_SESSION_ATTENDED=1`. agent-ping treats
`CLAUDE_CODE_SESSION_ATTENDED=0` or an `sdk-*` entrypoint as unattended.
Checked 2026-12-12 with a capture hook on a real `claude -p` turn: it runs
with `CLAUDE_CODE_ENTRYPOINT=sdk-cli` and `CLAUDE_CODE_SESSION_ATTENDED=0`,
and agent-ping recorded no wait. Scheduled tasks not checked yet; if one
pings, look at its environment in a capture hook and adjust `is_headless`.

Subagents fire `SubagentStop`, which isn't hooked.

## Session label

None. `~/projects/workspaces/hooks/claude-session-label.zsh` labels the
Herdr terminal with the session id for `ws`, not a human-readable name.
Pushes show the project folder instead.

## Link to the thread (Remote Control)

Not available yet (checked 2026-12-12). The hook payload and environment
carry the session id (`CLAUDE_CODE_SESSION_ID`, and in the desktop app
`CLAUDE_CODE_HOST_SESSION_ID=local_…`) but no Remote Control URL, and the
desktop app's `remote-control-state.json` only holds per-folder
environments, not per-session links. `link_for` returns "" until a source
for the URL turns up.
