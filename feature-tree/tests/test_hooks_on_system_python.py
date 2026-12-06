# tests/test_hooks_on_system_python.py
"""The hooks run on the system python3, which on a stock Mac is 3.9."""
import json
import subprocess
from pathlib import Path

import pytest

from feature_tree import mcp_server

SYSTEM_PYTHON = Path("/usr/bin/python3")
HOOKS = Path(__file__).parents[2]
pytestmark = pytest.mark.skipif(not SYSTEM_PYTHON.exists(), reason="no system Python")


def run(hook: str, cwd: Path) -> dict:
    result = subprocess.run([str(SYSTEM_PYTHON), str(HOOKS / hook)], input=json.dumps({"cwd": str(cwd)}),
                            capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def test_feature_tree_hook(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    mcp_server.add_feature(id="AUTH.login", name="Login", files=["src/gone.ts"])
    context = run("feature-tree/hooks/session_start.py", tmp_path)["hookSpecificOutput"]["additionalContext"]
    assert context.startswith("This project has a feature tree: 1 feature")
    assert "May be stale: AUTH.login" in context


def test_ft_mem_hook(tmp_path):
    (tmp_path / ".feat-tree" / "memories").mkdir(parents=True)
    (tmp_path / ".feat-tree" / "memories" / "handoff.md").write_text("Continue")
    context = run("ft-mem/hooks/session-start.py", tmp_path)["hookSpecificOutput"]["additionalContext"]
    assert "Continue" in context
