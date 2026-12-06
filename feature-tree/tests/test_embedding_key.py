# tests/test_embedding_key.py
"""Where the embedding API key comes from, and the note search shows when it's missing."""
from feature_tree import embeddings, mcp_server


def _clear_keys(monkeypatch):
    monkeypatch.delenv("FT_EMBEDDING_API_KEY", raising=False)
    monkeypatch.delenv("FT_PLUGIN_EMBEDDING_API_KEY", raising=False)


def test_no_key(monkeypatch):
    _clear_keys(monkeypatch)
    assert embeddings.get_embedding_config()["api_key"] == ""


def test_plugin_setting_is_used(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("FT_PLUGIN_EMBEDDING_API_KEY", "from-plugin")
    assert embeddings.get_embedding_config()["api_key"] == "from-plugin"


def test_environment_key_wins_over_plugin_setting(monkeypatch):
    monkeypatch.setenv("FT_EMBEDDING_API_KEY", "from-env")
    monkeypatch.setenv("FT_PLUGIN_EMBEDDING_API_KEY", "from-plugin")
    assert embeddings.get_embedding_config()["api_key"] == "from-env"


def test_empty_or_unfilled_values_count_as_unset(monkeypatch):
    monkeypatch.setenv("FT_EMBEDDING_API_KEY", "  ")
    monkeypatch.setenv("FT_PLUGIN_EMBEDDING_API_KEY", "${user_config.embedding_api_key}")
    assert embeddings.get_embedding_config()["api_key"] == ""


def _project_with_one_feature(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    db = mcp_server.get_db()
    db.add_feature(id="AUTH.login", name="Login")
    db.close()


def test_search_says_when_semantic_search_is_off(monkeypatch, tmp_path):
    _clear_keys(monkeypatch)
    _project_with_one_feature(monkeypatch, tmp_path)
    for result in (mcp_server.search_features("login"), mcp_server.search_workflows("login")):
        assert result.startswith("Keyword matches only")


def test_search_has_no_note_when_a_key_is_set(monkeypatch, tmp_path):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("FT_EMBEDDING_API_KEY", "set")
    _project_with_one_feature(monkeypatch, tmp_path)
    monkeypatch.setattr(embeddings, "search_features_semantic", lambda *a, **k: [])
    assert "Keyword matches only" not in mcp_server.search_features("login")
