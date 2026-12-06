#!/usr/bin/env python3
"""Session start hook: inject the project's CONTEXT.md and the workflow-first reminder."""
import json
import sys
from pathlib import Path


def main():
    try:
        input_data = json.load(sys.stdin)
    except json.JSONDecodeError:
        input_data = {}

    cwd = input_data.get("cwd", "")
    if not cwd:
        print(json.dumps({}))
        return

    # Build context
    context_parts = []

    # Workflow-first reminder
    context_parts.append("""## Workflow-First Approach

Start at the right zoom level:
- **Workflows** = broad context (user journeys)
- **Features** = focused context (atomic code units)  
- **Code** = finest detail (files, symbols)

Search before implementing. Update after implementing.""")

    # Check for CONTEXT.md
    context_file = Path(cwd) / ".feat-tree" / "CONTEXT.md"
    if context_file.exists():
        try:
            context_text = context_file.read_text(encoding="utf-8").strip()
            if not context_text.startswith("#"):
                context_text = "# CONTEXT\n\n" + context_text
            context_parts.append(context_text)
        except Exception:
            pass

    # handoff.md and the other memories are loaded by the ft-mem plugin's hook.

    output = {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": "\n\n".join(context_parts)
        }
    }
    print(json.dumps(output))


if __name__ == "__main__":
    main()
