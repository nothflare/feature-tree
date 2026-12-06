# tests/test_get_output.py
"""get_feature and get_workflow show everything, without truncation."""
from feature_tree import mcp_server


def test_get_feature_shows_full_text_and_lists(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    notes = "Uses bcrypt with cost 12. " * 20
    files = [f"src/auth/file{i}.ts" for i in range(8)]
    symbols = [{"name": f"fn{i}", "location": f"src/auth/file{i}.ts"} for i in range(8)]
    mcp_server.add_feature(id="AUTH.login", name="Login", technical_notes=notes,
                           files=files, code_symbols=symbols, confidence="LOW")
    out = mcp_server.get_feature("AUTH.login")
    assert notes in out
    assert all(f in out for f in files)
    assert "fn7 (src/auth/file7.ts)" in out
    assert "Confidence: LOW" in out


def test_get_workflow_shows_all_steps(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    steps = [f"Step number {i}" for i in range(15)]
    purpose = "Lets users sign in. " * 20
    mcp_server.add_workflow(id="USER.login_flow", name="Login flow", purpose=purpose, steps=steps)
    out = mcp_server.get_workflow("USER.login_flow")
    assert purpose.strip() in out
    assert "15. Step number 14" in out


def test_search_results_include_the_start_of_the_description(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.delenv("FT_EMBEDDING_API_KEY", raising=False)
    monkeypatch.delenv("FT_PLUGIN_EMBEDDING_API_KEY", raising=False)
    mcp_server.add_feature(id="AUTH.login", name="Login", description="User signs in. " * 30)
    mcp_server.add_workflow(id="USER.login_flow", name="Login flow", description="Short journey")
    assert '"description": "User signs in. User signs in.' in mcp_server.search_features("login")
    assert "…" in mcp_server.search_features("login")
    assert '"description": "Short journey"' in mcp_server.search_workflows("login")


def test_get_shows_the_name_and_unfinished_work_only_when_set(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    mcp_server.add_feature(id="AUTH.login", name="User Login")
    mcp_server.add_feature(id="AUTH.totp", name="One-time codes", being_modified="building")
    assert mcp_server.get_feature("AUTH.login").splitlines()[:2] == ["AUTH.login [planned]", "User Login"]
    assert mcp_server.get_feature("AUTH.totp").splitlines()[0] == "AUTH.totp [planned] [building]"
    mcp_server.add_workflow(id="USER.sign_in", name="Sign in")
    assert mcp_server.get_workflow("USER.sign_in").splitlines()[:2] == ["USER.sign_in [planned]", "Sign in"]
