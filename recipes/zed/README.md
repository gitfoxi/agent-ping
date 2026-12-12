# Zed recipe

No recipe yet: as of the installed Zed (checked 2026-12-12), Zed's own agent
offers no hook that runs a command when a turn ends or it waits on you. Its
settings have on-screen notifications for that, not commands. The only
"hooks" setting found in the app is for creating git worktrees.

What still works:

- **External agents in Zed** (`agent_servers`, ACP) such as Claude Code run
  their own hook system, so the Claude Code recipe may cover Claude Code
  inside Zed. Unverified: whether the ACP adapter loads
  `~/.claude/settings.json` hooks.
- If Zed adds agent hooks, map them as in `AGENTS.md`.
