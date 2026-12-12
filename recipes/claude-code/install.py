#!/usr/bin/env python3
"""Adds or removes agent-ping's hooks in Claude Code's settings.

  install.py install [--settings PATH]
  install.py remove  [--settings PATH]

Modelled on ~/projects/soft-gaze/scripts/hooks.py: backs up the settings
first, marks its own entries with "# agent-ping", and removes only those.
"""
import argparse
import json
import os
import pathlib
import shutil
import sys
import time

MARK = "# agent-ping"
SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "agent_ping.py"

# Your turn: finished, failed, wants permission, asked a question.
# You answered: a prompt, or the agent running a tool again.
EVENTS = [
    ("Stop", None),
    ("StopFailure", None),
    ("PermissionRequest", None),
    ("PreToolUse", "AskUserQuestion"),
    ("UserPromptSubmit", None),
    ("PostToolUse", None),
]


def command_for(script) -> str:
    return f'"{script}" claude-code {MARK}'


def strip_group(group):
    """The group without our command, or None if ours was all it had."""
    hooks = group.get("hooks", [])
    kept = [hook for hook in hooks if not hook.get("command", "").endswith(MARK)]
    if len(kept) == len(hooks):
        return group
    return {**group, "hooks": kept} if kept else None


def without_ours(settings):
    hooks = {}
    for event, groups in settings.get("hooks", {}).items():
        kept = [group for group in map(strip_group, groups) if group is not None]
        if kept or not groups:
            hooks[event] = kept
    result = dict(settings)
    if hooks or settings.get("hooks") == {}:
        result["hooks"] = hooks
    else:
        result.pop("hooks", None)
    return result


def with_ours(settings, script):
    result = without_ours(settings)
    result["hooks"] = dict(result.get("hooks", {}))
    for event, matcher in EVENTS:
        group = {"hooks": [{"type": "command", "command": command_for(script)}]}
        if matcher:
            group = {"matcher": matcher, **group}
        result["hooks"][event] = result["hooks"].get(event, []) + [group]
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["install", "remove"])
    parser.add_argument("--settings", type=pathlib.Path, default=pathlib.Path.home() / ".claude" / "settings.json")
    options = parser.parse_args(argv)

    path = options.settings.resolve()  # so a symlinked settings file stays a symlink
    before = {}
    if path.exists():
        try:
            before = json.loads(path.read_text())
        except ValueError as error:
            sys.exit(f"{path} isn't valid JSON, so it was left alone: {error}")

    after = with_ours(before, SCRIPT) if options.action == "install" else without_ours(before)
    if after == before:
        print("nothing to change")
        return

    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_name(path.name + ".agent-ping-draft")
    if path.exists():
        backup = path.with_name(f"{path.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(path, backup)
        shutil.copy2(path, draft)  # brings the file's permissions along
        print(f"backup: {backup}")
    draft.write_text(json.dumps(after, indent=2, ensure_ascii=False) + "\n")
    os.replace(draft, path)
    print(f"{options.action}: done, in {path}")


if __name__ == "__main__":
    main()
