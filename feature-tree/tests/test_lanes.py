# tests/test_lanes.py
"""Which features each lane is changing is read from git, with nothing recorded."""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from feature_tree import lanes, mcp_server, repo

HOOK = Path(__file__).parent.parent / "hooks" / "session_start.py"
GIT = ["git", "-c", "user.email=t@example.com", "-c", "user.name=t", "-c", "commit.gpgsign=false"]


def git(folder, *args, env=None):
    subprocess.run([*GIT, "-C", str(folder), *args], check=True, capture_output=True,
                   env={**os.environ, **(env or {})})


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def project(monkeypatch, tmp_path):
    main = (tmp_path / "repo").resolve()
    for name in ("a", "b", "c", "d"):
        write(main / "src" / f"{name}.ts", f"export function {name}() {{}}\n")
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(main)], check=True)
    git(main, "add", ".")
    git(main, "commit", "-qm", "init")
    git(main, "branch", "notes")
    wt = main / ".work" / "wt"
    git(main, "worktree", "add", "-q", str(wt / "notes"), "notes")
    write(wt / "notes" / "src" / "a.ts", "export function a() { return 'track' }\n")
    git(wt / "notes", "commit", "-qam", "track work on a")
    git(main, "worktree", "add", "-q", "-b", "lane-x", str(wt / "lane-x"), "notes")
    git(main, "worktree", "add", "-q", "-b", "lane-y", str(wt / "lane-y"), "notes")
    git(main, "worktree", "add", "-q", "-b", "lane-old", str(wt / "lane-old"), "main")
    git(main, "worktree", "add", "-q", "-b", "lane-idle", str(wt / "lane-idle"), "notes")
    write(wt / "lane-x" / "src" / "b.ts", "export function b() { return 'x' }\n")
    git(wt / "lane-x", "commit", "-qam", "feat: change b in lane x")
    write(wt / "lane-y" / "src" / "b.ts", "export function b() { return 'y' }\n")  # uncommitted
    write(wt / "lane-y" / "src" / "new.ts", "export function fresh() {}\n")        # untracked
    write(wt / "lane-old" / "src" / "d.ts", "export function d() { return 'old' }\n")
    git(wt / "lane-old", "commit", "-qam", "old prototype",
        env={"GIT_COMMITTER_DATE": "2026-11-01T12:00:00", "GIT_AUTHOR_DATE": "2026-11-01T12:00:00"})
    repo._layout.cache_clear()
    repo._worktrees.clear()
    mcp_server._lanes_cache.update(at=0.0, dir=None, lanes=[])
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(main))
    mcp_server.index(features=[
        {"id": "A.thing", "name": "Thing A", "files": ["src/a.ts"]},
        {"id": "B.thing", "name": "Thing B", "files": ["src/b.ts"]},
        {"id": "D.thing", "name": "Thing D", "files": ["src/d.ts"]},
    ])
    return main


def by_branch(found):
    return {l.branch: l for l in found}


def test_lanes_are_read_from_git(project):
    found = by_branch(lanes.attach_features(lanes.read_lanes(project), [
        {"id": "A.thing", "files": '["src/a.ts"]'}, {"id": "B.thing", "files": '["src/b.ts"]'},
        {"id": "D.thing", "files": '["src/d.ts"]'}]))
    assert found["lane-x"].base == "notes" and found["lane-x"].commits == 1
    assert found["lane-x"].features == ["B.thing"] and found["lane-x"].last_subject == "feat: change b in lane x"
    assert found["lane-y"].features == ["B.thing"] and found["lane-y"].unmapped == ["src/new.ts"]
    assert found["lane-y"].last_subject == "uncommitted changes"
    assert found["notes"].base == "main" and found["notes"].features == ["A.thing"]
    assert found["lane-idle"].files == []


def test_board_sorts_lanes_and_flags_collisions(project):
    out = mcp_server.lanes()
    assert out.startswith("Track notes, from main: 1 commit")
    assert "- lane-x, from notes: 1 commit" in out and "Changing B.thing." in out
    assert "Changed in more than one lane: B.thing (lane-x, lane-y)." in out
    assert "Parked (changes not merged, nothing in the last 24 hours): lane-old (1 feature," in out
    assert "No changes: lane-idle." in out
    assert "A.thing (" not in out.split("Changed in more than one lane")[1]  # the track doesn't collide with its lanes


def test_get_feature_and_search_name_the_lanes(project, monkeypatch):
    monkeypatch.delenv("FT_EMBEDDING_API_KEY", raising=False)
    monkeypatch.delenv("FT_PLUGIN_EMBEDDING_API_KEY", raising=False)
    out = mcp_server.get_feature("B.thing")
    assert re.search(r"Being changed in: lane-x \(last active [^)]+\), lane-y \(last active", out)
    assert "lane-old (parked, last active" in mcp_server.get_feature("D.thing")
    results = json.loads(mcp_server.search_features("Thing B").split("\n")[-1])
    assert next(r for r in results if r["id"] == "B.thing")["changing_in"] == ["lane-x", "lane-y"]


def test_session_summary_lists_lanes_in_progress(project):
    result = subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"cwd": str(project)}),
                            capture_output=True, text=True, check=True)
    context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "Lanes in progress: lane-x (1 feature), lane-y (1 feature)." in context
    assert "Changed in more than one lane: B.thing." in context


def test_map_has_the_lanes(project):
    html = (project / ".feat-tree" / "map.html").read_text()
    mcp_server._lanes_cache.update(at=0.0, dir=None, lanes=[])
    mcp_server.show_map()
    html = (project / ".feat-tree" / "map.html").read_text()
    data = json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S).group(1))
    states = {l["branch"]: l["state"] for l in data["lanes"]}
    assert states == {"notes": "track", "lane-x": "in progress", "lane-y": "in progress",
                      "lane-old": "parked", "lane-idle": "no changes"}
    assert data["clashes"] == {"B.thing": ["lane-x", "lane-y"]}


def test_no_lanes_without_worktrees(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    mcp_server._lanes_cache.update(at=0.0, dir=None, lanes=[])
    assert mcp_server.lanes() == "No lanes: this repository has no other git worktrees."
