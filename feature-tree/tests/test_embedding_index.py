# tests/test_embedding_index.py
"""Each embedding model gets its own index, and sync_index fills in what's missing."""
import pytest

from feature_tree import embeddings
from feature_tree.db import FeatureDB


def fake_embedding(text, config=None, input_type="document"):
    # Model "small" gives 3 numbers, any other model 5, like real models of different sizes.
    size = 3 if (config or embeddings.get_embedding_config())["model"] == "small" else 5
    return [float((len(text) + i) % 7) for i in range(size)]


@pytest.fixture
def project(monkeypatch, tmp_path):
    monkeypatch.setattr(embeddings, "_chroma_client", None)
    monkeypatch.setattr(embeddings, "request_embedding", fake_embedding)
    monkeypatch.setenv("FT_EMBEDDING_API_KEY", "test-key")
    monkeypatch.delenv("FT_EMBEDDING_MODEL", raising=False)
    db = FeatureDB(str(tmp_path / "features.db"))
    yield db, tmp_path
    db.close()


def queued_ids(db):
    return sorted(row[0] for row in db.conn.execute("SELECT item_id FROM embedding_queue"))


def test_collection_names_differ_per_model():
    a = embeddings.collection_name("features", "openai/text-embedding-3-small")
    b = embeddings.collection_name("features", "mongodb/voyage-4-large")
    assert a != b
    assert a.startswith("features-") and a.replace("-", "").isalnum()


def test_items_added_without_a_key_are_queued_later(monkeypatch, project):
    db, path = project
    db.add_feature(id="AUTH.login", name="Login")
    db.add_workflow(id="USER.login_flow", name="Login flow")
    db.add_feature(id="OLD.thing", name="Old", status="archived")
    assert embeddings.sync_index(db, path) == 2
    assert queued_ids(db) == ["AUTH.login", "USER.login_flow"]


def test_changing_the_model_rebuilds_the_index(monkeypatch, project):
    db, path = project
    monkeypatch.setenv("FT_EMBEDDING_MODEL", "small")
    db.add_feature(id="AUTH.login", name="Login")
    feature = db.get_feature("AUTH.login")
    assert embeddings.embed_feature(feature, path)
    assert embeddings.sync_index(db, path) == 0  # already indexed with "small"

    monkeypatch.setenv("FT_EMBEDDING_MODEL", "large")
    assert embeddings.sync_index(db, path) == 1  # missing from the new model's index
    client = embeddings.get_chroma_client(path)
    names = {getattr(c, "name", c) for c in client.list_collections()}
    assert embeddings.collection_name("features", "small") not in names

    assert embeddings.embed_feature(feature, path)
    assert embeddings.search_features_semantic("login", path) == ["AUTH.login"]


def test_unversioned_collections_from_v3_are_dropped(project):
    db, path = project
    client = embeddings.get_chroma_client(path)
    client.get_or_create_collection("features")
    client.get_or_create_collection("workflows")
    embeddings.sync_index(db, path)
    names = {getattr(c, "name", c) for c in client.list_collections()}
    assert "features" not in names and "workflows" not in names
