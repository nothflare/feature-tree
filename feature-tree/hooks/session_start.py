#!/usr/bin/env python3
"""Session start hook: inject the project's CONTEXT.md.

handoff.md and the other memories are loaded by the ft-mem plugin's hook.
"""
import json
import sys
from pathlib import Path


def main():
    try:
        input_data = json.load(sys.stdin)
    except json.JSONDecodeError:
        input_data = {}

    cwd = input_data.get("cwd", "")
    context_file = Path(cwd) / ".feat-tree" / "CONTEXT.md" if cwd else None
    if not context_file or not context_file.exists():
        print(json.dumps({}))
        return

    try:
        context_text = context_file.read_text(encoding="utf-8").strip()
    except Exception:
        print(json.dumps({}))
        return

    if not context_text.startswith("#"):
        context_text = "# CONTEXT\n\n" + context_text

    output = {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": context_text
        }
    }
    print(json.dumps(output))


if __name__ == "__main__":
    main()
