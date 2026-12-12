# Wiring a new harness into agent-ping

You are an agent asked to make harness X ping Michael's phone when it's his
turn. agent-ping does the deciding and sending; your job is a hook recipe.

1. **Find X's events.** Read its docs for hooks, extensions or plugins. You
   need, as far as X offers them:
   - your turn: *finished* (turn ended), *failed* (ended in error),
     *permission* (waits for an approval), *question* (asked the user);
   - *answered*: the user responded (new prompt, approval given, question
     answered), or the agent is running again.
2. **Call the script** from each hook, without waiting on it:
   ```bash
   /path/to/agent_ping.py event <finished|failed|permission|question|answered> \
     --harness <x> --session <id> --cwd <dir> [--label <name>] [--link <url>]
   ```
   `--session` is X's session/thread id (omit if none: the working
   directory stands in). Use a short lowercase harness name. The call
   returns in well under a second and always exits 0.
3. **No "answered" event?** Then don't send one. The harness gets the away
   rule only (ping when he's locked or idle); a blocked wait can't be told
   apart from one he already handled, so the "blocked while present" rule
   would misfire.
4. **Skip unattended runs** (print/batch/SDK modes) if X can tell you about
   them: nobody is there to ping.
5. **Test without walking away:**
   ```bash
   AGENT_PING_DRY_RUN=1 AGENT_PING_FAKE_IDLE=999 AGENT_PING_HOME=$(mktemp -d) <run X one turn>
   ```
   then read `$AGENT_PING_HOME/agent-ping.log` for a `DRY RUN:` line naming
   X. `agent_ping.py status` shows open waits.
6. **Write `recipes/<x>/README.md`:** install steps, the event mapping
   table, the evidence for each mapping (doc section, version, date), and
   what you could not check. Add X's display name to `HARNESS_NAMES` in
   `agent_ping.py` if it needs one.

Ask Michael before changing his real harness config; back it up first and
mark agent-ping's entries so they can be removed cleanly (see
`recipes/claude-code/install.py`).
