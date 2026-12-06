# tests/test_embedding_index.py
"""Vectors live in SQLite, one per item and model, and sync_index fills in what's missing."""
import pytest

from feature_tree import embeddings
from feature_tree.db import FeatureDB

CALLS = []


def fake_embedding(text, config=None, input_type="document"):
    CALLS.append(text)
    # Model "small" gives 3 numbers, any other model 5, like real models of different sizes.
    size = 3 if (config or embeddings.get_embedding_config())["model"] == "small" else 5
    return [float((len(text) + i) % 7) + 1.0 for i in range(size)]


@pytest.fixture
def project(monkeypatch, tmp_path):
    CALLS.clear()
    monkeypatch.setattr(embeddings, "request_embedding", fake_embedding)
    monkeypatch.setenv("FT_EMBEDDING_API_KEY", "test-key")
    monkeypatch.delenv("FT_EMBEDDING_MODEL", raising=False)
    db = FeatureDB(str(tmp_path / "features.db"))
    yield db, tmp_path
    db.close()


def queued_ids(db):
    return sorted(row[0] for row in db.conn.execute("SELECT item_id FROM embedding_queue"))


def stored(db):
    return sorted(tuple(r) for r in db.conn.execute("SELECT item_id, model FROM embeddings"))


def test_items_added_without_a_key_are_queued_later(project):
    db, path = project
    db.add_feature(id="AUTH.login", name="Login")
    db.add_workflow(id="USER.login_flow", name="Login flow")
    db.add_feature(id="OLD.thing", name="Old", status="archived")
    assert embeddings.sync_index(db, path) == 2
    assert queued_ids(db) == ["AUTH.login", "USER.login_flow"]


def test_unchanged_text_is_not_embedded_again(project):
    db, path = project
    db.add_feature(id="AUTH.login", name="Login")
    feature = db.get_feature("AUTH.login")
    assert embeddings.embed_feature(feature, path)
    assert embeddings.embed_feature(feature, path)
    assert len(CALLS) == 1
    assert embeddings.sync_index(db, path) == 0

    db.update_feature("AUTH.login", description="Sign in with a password")
    assert embeddings.sync_index(db, path) == 1  # text changed, vector is out of date


def test_changing_the_model_rebuilds_the_index(monkeypatch, project):
    db, path = project
    monkeypatch.setenv("FT_EMBEDDING_MODEL", "small")
    db.add_feature(id="AUTH.login", name="Login")
    feature = db.get_feature("AUTH.login")
    assert embeddings.embed_feature(feature, path)
    assert stored(db) == [("AUTH.login", "small")]

    monkeypatch.setenv("FT_EMBEDDING_MODEL", "large")
    assert embeddings.sync_index(db, path) == 1
    assert stored(db) == []  # the old model's vectors are gone

    assert embeddings.embed_feature(feature, path)
    assert embeddings.search_features_semantic("login", path) == ["AUTH.login"]


def test_archived_items_drop_out_of_search_at_once(project):
    db, path = project
    db.add_feature(id="AUTH.login", name="Login")
    embeddings.embed_feature(db.get_feature("AUTH.login"), path)
    assert embeddings.search_features_semantic("login", path) == ["AUTH.login"]
    db.update_feature("AUTH.login", status="archived")
    assert embeddings.search_features_semantic("login", path) == []


def test_search_ranks_by_similarity(monkeypatch, project):
    db, path = project
    vectors = {"login": [1.0, 0.0, 0.0], "refund": [0.0, 1.0, 0.0], "money back": [0.1, 0.9, 0.0]}

    def by_word(text, config=None, input_type="document"):
        return next(v for word, v in vectors.items() if word in text.lower())
    monkeypatch.setattr(embeddings, "request_embedding", by_word)
    db.add_feature(id="AUTH.login", name="Login")
    db.add_feature(id="PAY.refund", name="Refund")
    for fid in ("AUTH.login", "PAY.refund"):
        embeddings.embed_feature(db.get_feature(fid), path)
    assert embeddings.search_features_semantic("money back", path) == ["PAY.refund", "AUTH.login"]


def test_old_chroma_folder_is_removed(project):
    db, path = project
    (path / "chroma").mkdir()
    (path / "chroma" / "chroma.sqlite3").write_text("x")
    embeddings.sync_index(db, path)
    assert not (path / "chroma").exists()
