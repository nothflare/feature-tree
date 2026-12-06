# tests/test_freshness.py
"""Entries say when their files or symbols may no longer match the code."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from feature_tree import mcp_server, repo
from feature_tree.freshness import symbol_base

HOOK = Path(__file__).parent.parent / "hooks" / "session_start.py"
GIT = ["git", "-c", "user.email=t@example.com", "-c", "user.name=t", "-c", "commit.gpgsign=false"]


def git(folder, *args):
    subprocess.run([*GIT, "-C", str(folder), *args], check=True, capture_output=True)


@pytest.fixture
def project(monkeypatch, tmp_path):
    folder = (tmp_path / "repo").resolve()
    (folder / "src").mkdir(parents=True)
    (folder / "src" / "login.ts").write_text("export function handleLogin() {}\n")
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(folder)], check=True)
    git(folder, "add", ".")
    git(folder, "commit", "-qm", "init")
    repo._layout.cache_clear()
    repo._worktrees.clear()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(folder))
    mcp_server.add_feature(id="AUTH.login", name="Login", files=["src/login.ts"],
                           code_symbols=[{"name": "Auth.handleLogin(user:)", "location": "src/login.ts"}])
    return folder


def test_symbol_base():
    assert symbol_base("Library.addCategory(id:name:)") == "addCategory"
    assert symbol_base("Foo::bar") == "bar"
    assert symbol_base("handleLogin") == "handleLogin"


def test_a_matching_entry_is_marked_checked(project):
    assert "Checked: files and symbols found, no changes since" in mcp_server.get_feature("AUTH.login")


def test_a_missing_file_is_flagged(project):
    (project / "src" / "login.ts").unlink()
    assert "May be stale: missing src/login.ts" in mcp_server.get_feature("AUTH.login")


def test_a_renamed_symbol_is_flagged(project):
    (project / "src" / "login.ts").write_text("export function signIn() {}\n")
    out = mcp_server.get_feature("AUTH.login")
    assert "symbol not found: Auth.handleLogin(user:) in src/login.ts" in out


def test_committed_and_uncommitted_changes_are_flagged(project):
    (project / "src" / "login.ts").write_text("export function handleLogin() { return 1 }\n")
    assert "changed since" in mcp_server.get_feature("AUTH.login")  # uncommitted
    git(project, "commit", "-qam", "change")
    assert "changed since" in mcp_server.get_feature("AUTH.login")  # committed


def test_a_change_merged_from_a_lane_is_flagged(project):
    git(project, "checkout", "-qb", "lane")
    (project / "src" / "login.ts").write_text("export function handleLogin() { return 2 }\n")
    git(project, "commit", "-qam", "lane change")
    git(project, "checkout", "-q", "main")
    git(project, "merge", "-q", "--no-ff", "-m", "merge lane", "lane")
    assert "changed since" in mcp_server.get_feature("AUTH.login")


def test_checked_clears_the_mark(project):
    (project / "src" / "login.ts").write_text("export function handleLogin() { return 3 }\n")
    git(project, "commit", "-qam", "change")
    mcp_server.update_feature("AUTH.login", checked=True)
    assert "Checked: files and symbols found" in mcp_server.get_feature("AUTH.login")


def test_search_results_carry_the_reason(project, monkeypatch):
    monkeypatch.delenv("FT_EMBEDDING_API_KEY", raising=False)
    monkeypatch.delenv("FT_PLUGIN_EMBEDDING_API_KEY", raising=False)
    (project / "src" / "login.ts").unlink()
    results = json.loads(mcp_server.search_features("login").split("\n", 1)[1])
    assert results[0]["may_be_stale"] == "missing src/login.ts"


def test_session_hook_names_stale_entries(project):
    (project / "src" / "login.ts").unlink()
    result = subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"cwd": str(project)}),
                            capture_output=True, text=True, check=True)
    context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "May be stale: AUTH.login (files missing" in context


def test_planned_entries_without_code_are_not_checked(project):
    mcp_server.add_feature(id="AUTH.totp", name="One-time codes")
    out = mcp_server.get_feature("AUTH.totp")
    assert "May be stale" not in out and "Checked:" not in out


def test_index_can_confirm_many_entries(project):
    (project / "src" / "login.ts").write_text("export function handleLogin() { return 9 }\n")
    git(project, "commit", "-qam", "change")
    assert "changed since" in mcp_server.get_feature("AUTH.login")
    out = json.loads(mcp_server.index(features=[{"id": "AUTH.login", "checked": True}]))
    assert out["updated"] == ["AUTH.login"]
    assert "Checked: files and symbols found" in mcp_server.get_feature("AUTH.login")
