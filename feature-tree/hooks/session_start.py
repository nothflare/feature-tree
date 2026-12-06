#!/usr/bin/env python3
"""Session start hook: describe the project's feature tree, and inject its CONTEXT.md.

handoff.md and the other memories are loaded by the ft-mem plugin's hook.
Runs on the system Python, so it uses only the standard-library parts of the plugin.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from feature_tree import lanes as lane_reader  # noqa: E402
from feature_tree.freshness import Checker  # noqa: E402
from feature_tree.repo import map_root  # noqa: E402


def plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def describe_tree(db_path: Path, checkout: Path) -> str | None:
    """A few lines about the feature tree, or None if it can't be read."""
    try:
        # Not mode=ro: older SQLite builds, such as macOS's Python 3.9, can't open a WAL
        # database read-only after its last writer closed. The hook only reads.
        conn = sqlite3.connect(str(db_path), timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            features = [dict(r) for r in conn.execute("SELECT * FROM features WHERE status != 'archived'")]
            workflows = conn.execute("SELECT COUNT(*) FROM workflows WHERE status != 'archived'").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error:
        return None

    planned = sum(1 for f in features if f.get("status") == "planned")
    planned_text = f", {planned} of them planned" if planned else ""
    lines = [
        f"This project has a feature tree: {plural(len(features), 'feature')}{planned_text}, "
        f"and {plural(workflows, 'workflow')}."
    ]

    unfinished = sorted(
        (f["id"], f["being_modified"]) for f in features
        if f.get("being_modified") and f["being_modified"] != "none"
    )
    if unfinished:
        lines.append("Unfinished work: " + ", ".join(f"{fid} ({state})" for fid, state in unfinished) + ".")

    try:
        found = lane_reader.attach_features(lane_reader.read_lanes(checkout), features)
    except Exception:
        found = []
    if found:
        import time
        tracks = {l.base for l in found}
        in_progress = [l for l in lane_reader.sort_out(found, time.time())[0] if l.branch not in tracks]
        if in_progress:
            lines.append("Lanes in progress: " + ", ".join(
                f"{l.branch} ({plural(len(l.features), 'feature')})" for l in in_progress) + ".")
            clashes = lane_reader.collisions(in_progress)
            if clashes:
                lines.append("Changed in more than one lane: " + ", ".join(clashes) + ". lanes shows the details.")

    checker = Checker(checkout)
    stale = sorted(f["id"] for f in features if checker.problems(f))
    if stale:
        shown = ", ".join(stale[:5]) + (f" and {len(stale) - 5} more" if len(stale) > 5 else "")
        lines.append(
            f"May be stale: {shown} (files missing, symbols not found, or files changed since "
            "the entry was written). get_feature shows the details."
        )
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

    session = Path(cwd)
    own_dir = session / ".feat-tree"
    map_dir = map_root(session) / ".feat-tree"
    context_parts = []

    if (map_dir / "features.db").exists():
        summary = describe_tree(map_dir / "features.db", session)
        if summary:
            if map_dir.resolve() != own_dir.resolve():
                summary = summary.replace(
                    "This project has a feature tree:",
                    "This project has a feature tree, the main checkout's, shared by all worktrees:", 1)
            context_parts.append(summary)

    context_file = own_dir / "CONTEXT.md"
    if not context_file.exists():
        context_file = map_dir / "CONTEXT.md"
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
