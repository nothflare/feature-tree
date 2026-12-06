#!/usr/bin/env python3
"""
ft-mem SessionStart hook.
Loads the handoff note and lists the other memories for session continuity.
"""
import json
import sys
import os
from datetime import datetime, timezone
from pathlib import Path


def archive_handoff(handoff_file: Path, memories_dir: Path):
    """Move a loaded handoff note to memories/archive/, so the next session doesn't load it again."""
    archive_dir = memories_dir / "archive"
    archive_dir.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%SZ")
    target = archive_dir / f"handoff-{stamp}.md"
    handoff_file.rename(target)
    return target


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
    archived_to = None
    if handoff_file.exists():
        try:
            handoff_content = handoff_file.read_text(encoding="utf-8").strip()
            archived_to = archive_handoff(handoff_file, memories_dir)
        except Exception:
            pass

    context_parts = []
    if handoff_content:
        moved = (
            f"\n\n(This note is read once. It has been moved to .feat-tree/memories/archive/{archived_to.name}.)"
            if archived_to else ""
        )
        context_parts.append(f"# Session Handoff\n\n{handoff_content}{moved}")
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
