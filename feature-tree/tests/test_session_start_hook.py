# tests/test_session_start_hook.py
"""The session-start hook describes the feature tree and stays silent without one."""
import json
import subprocess
import sys
from pathlib import Path

from feature_tree import mcp_server

HOOK = Path(__file__).parent.parent / "hooks" / "session_start.py"


def run_hook(cwd: Path) -> dict:
    result = subprocess.run(
        [sys.executable, str(HOOK)], input=json.dumps({"cwd": str(cwd)}),
        capture_output=True, text=True, check=True,
    )
    return json.loads(result.stdout)


def test_silent_without_a_feature_tree(tmp_path):
    assert run_hook(tmp_path) == {}


def test_describes_the_feature_tree(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    mcp_server.add_feature(id="AUTH.login", name="Login", status="active")
    mcp_server.add_feature(id="AUTH.session", name="Session", being_modified="building")
    mcp_server.add_workflow(id="USER.login_flow", name="Login flow", depends_on=["AUTH.login"])
    context = run_hook(tmp_path)["hookSpecificOutput"]["additionalContext"]
    assert "2 features, 1 of them planned, and 1 workflow." in context
    assert "Unfinished work: AUTH.session (building)." in context


def test_includes_context_md(tmp_path):
    (tmp_path / ".feat-tree").mkdir()
    (tmp_path / ".feat-tree" / "CONTEXT.md").write_text("Product notes")
    context = run_hook(tmp_path)["hookSpecificOutput"]["additionalContext"]
    assert context == "# CONTEXT\n\nProduct notes"
