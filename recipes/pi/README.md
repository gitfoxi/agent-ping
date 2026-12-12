# Pi recipe

```bash
ln -s ~/projects/agent-ping/recipes/pi/agent-ping.ts ~/.pi/agent/extensions/agent-ping.ts
```

Then `/reload` in Pi, or start a new Pi. If the repo lives elsewhere, set
`AGENT_PING=/path/to/agent_ping.py` in the environment Pi starts from.

| Pi event | agent-ping event |
|----------|------------------|
| `agent_settled` | finished |
| `ui_prompt_start`, `kind == "confirm"` | permission |
| `ui_prompt_start`, other kinds | question |
| `ui_prompt_end` | answered |
| `input` | answered |

Evidence (Pi 1.8.0 docs, `docs/extensions.md` in the installed package):

- `agent_end` is not final: Pi may still retry, compact or run queued
  messages. `agent_settled` is the "Pi won't continue on its own" signal,
  so it maps to finished.
- `ui_prompt_start`/`ui_prompt_end` wrap every blocking dialog. Pi's own
  terminal status reports `confirm()` as "permission" and `select()` /
  `input()` as "question"; the extension does the same.
- No separate "failed" event exists; an errored or aborted run also ends in
  `agent_settled` and is reported as finished.
- Print and JSON modes (`ctx.hasUI == false`) are skipped: nobody is
  attending them. RPC mode (used by front ends) counts.

Session id comes from `ctx.sessionManager.getSessionId()`, label from
`pi.getSessionName()` (set with `/name`).

Checked 2026-12-12: one real turn in `pi --mode rpc` with the extension
loaded logged `Pi · <folder> | finished`. Not checked yet: permission and
question dialogs (they need an extension that shows one).

## Link to the thread (Herdr/Heeler)

Not available yet (checked 2026-12-12). The Mac Herdr app
(`~/Applications/Herdr.app`, `dev.herdr.app`) declares no URL scheme, and
Heeler's Pi extension contains no session URLs. Whether Heeler on the iPhone
accepts a link to a session is unknown; it couldn't be checked from the Mac.
