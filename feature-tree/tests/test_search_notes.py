# tests/test_search_notes.py
"""Search results explain when semantic search failed or the index is incomplete."""
import httpx
import pytest

from feature_tree import embeddings, mcp_server


def fake_embedding(text, config=None):
    return [float((len(text) + i) % 7) for i in range(4)]


@pytest.fixture
def project(monkeypatch, tmp_path):
    monkeypatch.setattr(embeddings, "_chroma_client", None)
    monkeypatch.setenv("FT_EMBEDDING_API_KEY", "test-key")
    monkeypatch.delenv("FT_EMBEDDING_MODEL", raising=False)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(mcp_server, "_ensure_embed_worker", lambda: None)
    db = mcp_server.get_db()
    db.add_feature(id="AUTH.login", name="Login")
    db.add_feature(id="AUTH.logout", name="Logout")
    yield db, tmp_path / ".feat-tree"
    db.close()


def index(db, path, feature_id):
    config = embeddings.get_embedding_config()
    client = embeddings.get_chroma_client(path)
    collection = embeddings.get_collection(client, "features", config["model"])
    collection.upsert(ids=[feature_id], embeddings=[fake_embedding(feature_id)],
                      documents=[feature_id], metadatas=[{"status": "planned"}])


def test_rejected_key_is_explained(monkeypatch, project):
    db, path = project
    index(db, path, "AUTH.login")
    request = httpx.Request("POST", "https://openrouter.ai/api/v1/embeddings")
    monkeypatch.setattr(embeddings.httpx, "post", lambda *a, **k: httpx.Response(
        401, json={"error": {"message": "No auth credentials found"}}, request=request))
    result = mcp_server.search_features("login")
    assert result.startswith("Keyword matches only: semantic search failed (the embedding API "
                             "returned HTTP 401: No auth credentials found).")
    assert "AUTH.login" in result  # keyword results still come back


def test_connection_failure_is_explained(monkeypatch, project):
    db, path = project
    index(db, path, "AUTH.login")

    def fail(*a, **k):
        raise httpx.ConnectError("no network")
    monkeypatch.setattr(embeddings.httpx, "post", fail)
    assert "the embedding request failed (ConnectError)" in mcp_server.search_features("login")


def test_incomplete_index_is_explained(monkeypatch, project):
    db, path = project
    index(db, path, "AUTH.login")
    monkeypatch.setattr(embeddings, "request_embedding", lambda text, config, input_type="document": fake_embedding(text))
    result = mcp_server.search_features("login")
    assert result.startswith("The semantic index covers 1 of 2 features so far.")


def test_no_note_when_everything_is_indexed(monkeypatch, project):
    db, path = project
    index(db, path, "AUTH.login")
    index(db, path, "AUTH.logout")
    monkeypatch.setattr(embeddings, "request_embedding", lambda text, config, input_type="document": fake_embedding(text))
    assert mcp_server.search_features("login").startswith("[")


def test_queries_and_documents_are_labelled(monkeypatch, project):
    db, path = project
    index(db, path, "AUTH.login")
    sent = []
    request = httpx.Request("POST", "https://openrouter.ai/api/v1/embeddings")

    def record(*args, **kwargs):
        sent.append(kwargs["json"]["input_type"])
        return httpx.Response(200, json={"data": [{"embedding": fake_embedding("x"), "index": 0}]}, request=request)
    monkeypatch.setattr(embeddings.httpx, "post", record)
    mcp_server.search_features("login")
    embeddings.embed_feature(db.get_feature("AUTH.logout"), path)
    assert sent == ["query", "document"]
