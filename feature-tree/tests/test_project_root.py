# tests/test_project_root.py
"""The server finds its project from CLAUDE_PROJECT_DIR, falling back to the working directory."""
from pathlib import Path

from feature_tree import mcp_server


def test_uses_claude_project_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.chdir(Path(__file__).parent)
    assert mcp_server.get_project_root() == tmp_path


def test_falls_back_to_working_directory(monkeypatch, tmp_path):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    assert mcp_server.get_project_root().resolve() == tmp_path.resolve()


def test_database_is_created_in_the_project(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    db = mcp_server.get_db()
    db.close()
    assert (tmp_path / ".feat-tree" / "features.db").exists()
