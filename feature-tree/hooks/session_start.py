#!/usr/bin/env python3
"""Session start hook: say whether the project has a feature tree, and inject its CONTEXT.md.

handoff.md and the other memories are loaded by the ft-mem plugin's hook.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path


def plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def describe_tree(db_path: Path) -> str | None:
    """One or two lines about the project's feature tree, or None if it can't be read."""
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            features = conn.execute(
                "SELECT COUNT(*), SUM(status = 'planned') FROM features WHERE status != 'archived'"
            ).fetchone()
            workflows = conn.execute(
                "SELECT COUNT(*) FROM workflows WHERE status != 'archived'"
            ).fetchone()[0]
            unfinished = conn.execute(
                "SELECT id, being_modified FROM features "
                "WHERE being_modified IS NOT NULL AND being_modified != 'none' AND status != 'archived' "
                "ORDER BY id"
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return None

    feature_count, planned = features[0], features[1] or 0
    planned_text = f", {planned} of them planned" if planned else ""
    lines = [
        f"This project has a feature tree: {plural(feature_count, 'feature')}{planned_text}, "
        f"and {plural(workflows, 'workflow')}."
    ]
    if unfinished:
        items = ", ".join(f"{fid} ({state})" for fid, state in unfinished)
        lines.append(f"Unfinished work: {items}.")
    return "\n".join(lines)


def main():
    try:
        input_data = json.load(sys.stdin)
    except json.JSONDecodeError:
        input_data = {}

    cwd = input_data.get("cwd", "")
    if not cwd:
        print(json.dumps({}))
        return

    feat_tree_dir = Path(cwd) / ".feat-tree"
    context_parts = []

    db_path = feat_tree_dir / "features.db"
    if db_path.exists():
        summary = describe_tree(db_path)
        if summary:
            context_parts.append(summary)

    context_file = feat_tree_dir / "CONTEXT.md"
    if context_file.exists():
        try:
            context_text = context_file.read_text(encoding="utf-8").strip()
            if context_text and not context_text.startswith("#"):
                context_text = "# CONTEXT\n\n" + context_text
            if context_text:
                context_parts.append(context_text)
        except Exception:
            pass

    if not context_parts:
        print(json.dumps({}))
        return

    output = {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": "\n\n".join(context_parts)
        }
    }
    print(json.dumps(output))


if __name__ == "__main__":
    main()
