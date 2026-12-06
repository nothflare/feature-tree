# tests/test_no_tree.py
"""Read-only tools leave projects without a feature tree untouched."""
from feature_tree import mcp_server


def test_read_tools_create_nothing(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    results = [
        mcp_server.search_features("login"),
        mcp_server.search_workflows("login"),
        mcp_server.get_feature("AUTH.login"),
        mcp_server.get_workflow("USER.login_flow"),
        mcp_server.update_feature("AUTH.login", name="Login"),
        mcp_server.update_workflow("USER.login_flow", purpose="x"),
        mcp_server.delete_feature("AUTH.login"),
        mcp_server.delete_workflow("USER.login_flow"),
        mcp_server.resync_fts(),
    ]
    assert all(r == mcp_server.NO_TREE for r in results)
    assert not (tmp_path / ".feat-tree").exists()


def test_memories_alone_are_not_a_feature_tree(monkeypatch, tmp_path):
    (tmp_path / ".feat-tree" / "memories").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    assert mcp_server.search_features("login") == mcp_server.NO_TREE
    assert not (tmp_path / ".feat-tree" / "features.db").exists()


def test_add_feature_creates_the_tree(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    mcp_server.add_feature(id="AUTH.login", name="Login")
    assert (tmp_path / ".feat-tree" / "features.db").exists()
    assert "AUTH.login" in mcp_server.search_features("login")


def test_search_says_when_the_tree_is_empty(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    mcp_server.get_db().close()
    assert mcp_server.search_features("login").startswith("The feature tree is empty.")


def test_unknown_and_duplicate_ids_are_reported(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    mcp_server.add_feature(id="AUTH.login", name="Login")
    assert "already exists" in mcp_server.add_feature(id="AUTH.login", name="Login")
    assert "not found" in mcp_server.update_feature(id="AUTH.logout", name="Logout")
    mcp_server.add_workflow(id="USER.login_flow", name="Login flow", depends_on=["AUTH.login"])
    assert "already exists" in mcp_server.add_workflow(id="USER.login_flow", name="Login flow")
    assert "not found" in mcp_server.update_workflow(id="USER.other", purpose="x")
