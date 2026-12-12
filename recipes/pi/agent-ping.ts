// agent-ping for Pi: tells agent_ping.py when Pi is waiting on you.
// Copy (or symlink) into ~/.pi/agent/extensions/. Node built-ins only.
// Event mapping and evidence: recipes/pi/README.md.

import { execFile } from "node:child_process";
import { homedir } from "node:os";
import { join } from "node:path";

const SCRIPT = process.env.AGENT_PING ?? join(homedir(), "projects", "agent-ping", "agent_ping.py");

export default function agentPing(pi: any) {
  function ping(event: string, ctx: any) {
    // Print and JSON modes have no one to wait on.
    if (!ctx?.hasUI) return;
    try {
      const args = ["event", event, "--harness", "pi", "--cwd", ctx.cwd ?? process.cwd()];
      const session = ctx.sessionManager?.getSessionId?.();
      if (session) args.push("--session", session);
      const label = pi.getSessionName?.();
      if (label) args.push("--label", label);
      execFile(SCRIPT, args, { timeout: 5000 }, () => {}).unref();
    } catch {
      // never let agent-ping break Pi
    }
  }

  pi.on("agent_settled", async (_event: any, ctx: any) => ping("finished", ctx));
  pi.on("ui_prompt_start", async (event: any, ctx: any) =>
    ping(event?.kind === "confirm" ? "permission" : "question", ctx));
  pi.on("ui_prompt_end", async (_event: any, ctx: any) => ping("answered", ctx));
  pi.on("input", async (_event: any, ctx: any) => {
    ping("answered", ctx);
    // undefined keeps Pi's normal input handling
  });
}
