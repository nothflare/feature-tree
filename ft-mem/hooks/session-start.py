#!/usr/bin/env python3
"""
ft-mem SessionStart hook.
Loads the handoff note and lists the other memories for session continuity.
"""
import json
import sys
import os
from pathlib import Path


def main():
    try:
        input_data = json.load(sys.stdin)
    except json.JSONDecodeError:
        input_data = {}

    cwd = input_data.get("cwd", os.getcwd())
    memories_dir = Path(cwd) / ".feat-tree" / "memories"
    handoff_file = memories_dir / "handoff.md"

    if not memories_dir.exists():
        print(json.dumps({}))
        return

    memory_files = sorted(f.stem for f in memories_dir.glob("*.md") if f.stem != "handoff")

    handoff_content = ""
    if handoff_file.exists():
        try:
            handoff_content = handoff_file.read_text(encoding="utf-8").strip()
        except Exception:
            pass

    context_parts = []
    if handoff_content:
        context_parts.append(f"# Session Handoff\n\n{handoff_content}")
    if memory_files:
        context_parts.append(
            f"Other memories: {', '.join(memory_files)}\n"
            "Read from .feat-tree/memories/<name>.md if needed."
        )

    if not context_parts:
        print(json.dumps({}))
        return

    output = {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": "\n\n---\n\n".join(context_parts)
        }
    }
    print(json.dumps(output))


if __name__ == "__main__":
    main()
