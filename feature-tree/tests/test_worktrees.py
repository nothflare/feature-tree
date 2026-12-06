# tests/test_worktrees.py
"""Every worktree of a repository shares the main checkout's map, and paths are stored once."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from feature_tree import mcp_server, repo

HOOK = Path(__file__).parent.parent / "hooks" / "session_start.py"
GIT = ["git", "-c", "user.email=t@example.com", "-c", "user.name=t", "-c", "commit.gpgsign=false"]


@pytest.fixture
def checkout(tmp_path):
    main = (tmp_path / "repo").resolve()
    (main / "src").mkdir(parents=True)
    (main / "src" / "a.ts").write_text("export function a() {}")
    subprocess.run([*GIT, "init", "-q", str(main)], check=True)
    subprocess.run([*GIT, "-C", str(main), "add", "."], check=True)
    subprocess.run([*GIT, "-C", str(main), "commit", "-qm", "init"], check=True)
    lane = main / ".work" / "wt" / "lane"
    subprocess.run([*GIT, "-C", str(main), "worktree", "add", "-q", "-b", "lane", str(lane)], check=True)
    repo._layout.cache_clear()
    repo._worktrees.clear()
    return main, lane


def test_a_worktree_uses_the_main_checkouts_map(monkeypatch, checkout):
    main, lane = checkout
    assert repo.map_root(lane) == main
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(lane))
    mcp_server.add_feature(id="AUTH.login", name="Login")
    assert (main / ".feat-tree" / "features.db").exists()
    assert not (lane / ".feat-tree").exists()


def test_paths_from_any_worktree_are_stored_relative(checkout):
    main, lane = checkout
    for given in ["src/a.ts", "./src/a.ts", str(main / "src/a.ts"), str(lane / "src/a.ts"), ".work/wt/lane/src/a.ts"]:
        assert repo.project_relative(given, lane) == "src/a.ts", given
        assert repo.project_relative(given, main) == "src/a.ts", given
    assert repo.project_relative("/elsewhere/x.ts", main) == "/elsewhere/x.ts"


def test_update_feature_stores_worktree_paths_relative(monkeypatch, checkout):
    main, lane = checkout
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(lane))
    mcp_server.add_feature(id="AUTH.login", name="Login", files=[str(lane / "src/a.ts")],
                           code_symbols=[{"name": "a", "location": str(lane / "src/a.ts")}])
    mcp_server.update_feature("AUTH.login", add={"files": [str(lane / "src/b.ts")]})
    out = mcp_server.get_feature("AUTH.login")
    assert "Files: src/a.ts, src/b.ts" in out and "a (src/a.ts)" in out


def test_a_worktree_with_its_own_map_keeps_it(checkout):
    main, lane = checkout
    (lane / ".feat-tree").mkdir()
    (lane / ".feat-tree" / "features.db").write_bytes(b"")
    assert repo.map_root(lane) == lane


def test_outside_git_the_folder_is_the_project(tmp_path):
    folder = (tmp_path / "plain").resolve()
    folder.mkdir()
    assert repo.map_root(folder) == folder
    assert repo.project_relative(str(folder / "src/a.ts"), folder) == "src/a.ts"


def test_session_hook_in_a_worktree_describes_the_shared_map(monkeypatch, checkout):
    main, lane = checkout
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(main))
    mcp_server.add_feature(id="AUTH.login", name="Login")
    result = subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"cwd": str(lane)}),
                            capture_output=True, text=True, check=True)
    context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
    assert context.startswith("This project has a feature tree, the main checkout's, shared by all worktrees: 1 feature")


def test_code_only_in_another_worktree_is_not_stale(monkeypatch, checkout):
    main, lane = checkout
    (lane / "src" / "new.ts").write_text("export function fresh() {}")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(main))
    mcp_server.add_feature(id="NEW.thing", name="New thing", files=["src/new.ts"],
                           code_symbols=[{"name": "fresh", "location": "src/new.ts"}])
    out = mcp_server.get_feature("NEW.thing")
    assert "May be stale" not in out
    assert "Not in this checkout yet, only on other branches (lane): src/new.ts" in out
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(lane))
    out = mcp_server.get_feature("NEW.thing")
    assert "Checked: files and symbols found" in out and "Not in this checkout" not in out


def test_search_names_the_branch_in_one_word(monkeypatch, checkout):
    main, lane = checkout
    (lane / "src" / "new.ts").write_text("export function fresh() {}")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(main))
    monkeypatch.delenv("FT_EMBEDDING_API_KEY", raising=False)
    monkeypatch.delenv("FT_PLUGIN_EMBEDDING_API_KEY", raising=False)
    mcp_server.add_feature(id="NEW.thing", name="New thing", files=["src/new.ts"])
    result = json.loads(mcp_server.search_features("New thing").split("\n", 1)[1])[0]
    assert result["only_on_branch"] == "lane" and "not_in_this_checkout" not in result
