# TODO

- [ ] Live-check Claude Code on the real phone: walk away from a running agent (push ~3 min after it stops); leave a permission prompt open in one thread while working in another (push at ~5 min)
- [ ] Pi: check a permission/question dialog pings (extension installed 2026-12-12 as a symlink in ~/.pi/agent/extensions)
- [ ] Thread links in pushes: find a source for Claude Code's Remote Control session URL, and whether Heeler (iPhone) takes a link to a session; then fill in `link_for` (see recipes/*/README.md)
- [ ] Soft Gaze: have it leave a "sitting" marker file and set `sitting_marker` (change in soft-gaze)
- [ ] Ideas from prior art, undecided: keep the Mac awake while an agent runs (BlackFlare, Lockpaw); approve/deny permissions from the phone (adrian-gomez/claude-ntfy-hook, MIT: a reply topic + ntfy action buttons; could be adopted as-is or folded in for away-only); usage-limit warnings (code-notify)
- [ ] v2: agents on servers / remote tmux (open problem; may not be worth it)
- [ ] v2: "finished" may not mean done (follow-ups in mind); watch whether pings for finished turns while present are missed
- [ ] v2: other machines (work Macs: Codex CLI, Copilot CLI recipes; per-machine config)
- [ ] Minor: waits whose push failed never expire from `status`; `log()` is silent if the state dir is unwritable
