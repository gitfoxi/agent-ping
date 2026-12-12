# agent-ping

When an agent needs you and you've stepped away, your phone gets a push.

Not built yet; see `docs/handoff.md`.

## Decisions

- **2026-12-12: one script for every harness.** Each harness only gets a
  short hook recipe that calls it.
- **2026-12-12: ntfy first, behind a pluggable sender.** ntfy fits a
  one-way ping with the least setup per machine (one HTTPS POST, no
  account). Sending lives in its own small function so another channel,
  such as the Telegram bot already in the Keychain, can be added later.
  Two-way replies (answering an agent from the phone) would be the reason
  to add Telegram, and may be a project of its own.
