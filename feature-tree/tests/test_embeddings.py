# tests/test_embeddings.py
"""Test embeddings module (without API key - FTS fallback only)."""
import json

from feature_tree import embeddings


def test_feature_to_text():
    """Convert feature to searchable text."""
    feature = {
        "id": "AUTH.login",
        "name": "User Login",
        "description": "Handle user authentication",
        "technical_notes": "Uses bcrypt",
        "files": json.dumps(["src/auth/login.ts"]),
        "code_symbols": json.dumps([{"name": "handleLogin", "location": "src/auth/login.ts", "valid": True}])
    }

    text = embeddings.feature_to_text(feature)

    assert "AUTH.login" in text
    assert "User Login" in text
    assert "authentication" in text
    assert "bcrypt" in text
    assert "src/auth/login.ts" in text
    assert "handleLogin" in text


def test_workflow_to_text():
    """Convert workflow to searchable text."""
    workflow = {
        "id": "USER.login_flow",
        "name": "Login Flow",
        "description": "User signs in with credentials",
        "purpose": "Authenticate users",
        "depends_on": json.dumps(["AUTH.login", "AUTH.session"])
    }

    text = embeddings.workflow_to_text(workflow)

    assert "USER.login_flow" in text
    assert "Login Flow" in text
    assert "credentials" in text
    assert "AUTH.login" in text


def _clear_keys(monkeypatch):
    for name in ("FT_EMBEDDING_API_KEY", "FT_PLUGIN_EMBEDDING_API_KEY"):
        monkeypatch.delenv(name, raising=False)


def test_get_embedding_no_api_key(monkeypatch):
    """Without API key, get_embedding returns None."""
    _clear_keys(monkeypatch)
    assert embeddings.get_embedding("test text") is None


def test_semantic_search_fallback(monkeypatch, tmp_path):
    """Semantic search returns empty list when no API key (FTS fallback handles it)."""
    _clear_keys(monkeypatch)
    assert embeddings.search_features_semantic("test", tmp_path) == []


def test_embed_feature_no_api_key(monkeypatch, tmp_path):
    """embed_feature returns False when no API key."""
    _clear_keys(monkeypatch)
    feature = {"id": "TEST", "name": "Test", "status": "planned"}
    assert embeddings.embed_feature(feature, tmp_path) is False


def test_get_embedding_config(monkeypatch):
    """Config reads from environment with defaults."""
    _clear_keys(monkeypatch)
    monkeypatch.delenv("FT_EMBEDDING_ENDPOINT", raising=False)
    monkeypatch.delenv("FT_EMBEDDING_MODEL", raising=False)

    config = embeddings.get_embedding_config()
    assert config["endpoint"] == "https://openrouter.ai/api/v1/embeddings"
    assert config["model"] == embeddings.DEFAULT_MODEL == "mongodb/voyage-4-large"
    assert config["api_key"] == ""

    monkeypatch.setenv("FT_EMBEDDING_ENDPOINT", "https://custom.api/embeddings")
    monkeypatch.setenv("FT_EMBEDDING_MODEL", "custom-model")
    monkeypatch.setenv("FT_EMBEDDING_API_KEY", "test-key")

    config = embeddings.get_embedding_config()
    assert config["endpoint"] == "https://custom.api/embeddings"
    assert config["model"] == "custom-model"
    assert config["api_key"] == "test-key"
