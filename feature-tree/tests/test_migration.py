# tests/test_migration.py
"""Test v2→v3 migration."""
import json
import os
import sqlite3
import tempfile
from feature_tree.db import FeatureDB


def test_migrate_status_in_progress():
    """in_progress → active + being_modified=building"""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "features.db")

        # Create v2 database manually
        conn = sqlite3.connect(db_path)
        conn.execute("""
            CREATE TABLE features (
                id TEXT PRIMARY KEY,
                parent_id TEXT,
                name TEXT NOT NULL,
                description TEXT,
                status TEXT DEFAULT 'planned',
                code_symbols TEXT,
                files TEXT,
                technical_notes TEXT,
                commit_ids TEXT,
                uses TEXT,
                confidence TEXT,
                created_at TEXT,
                updated_at TEXT
            )
        """)
        conn.execute("""
            INSERT INTO features (id, name, status)
            VALUES ('test', 'Test Feature', 'in_progress')
        """)
        conn.commit()
        conn.close()

        # Open with FeatureDB (triggers migration)
        db = FeatureDB(db_path)
        feature = db.get_feature('test')

        assert feature['status'] == 'active'
        assert feature['being_modified'] == 'building'
        db.close()


def test_migrate_status_done():
    """done → active (being_modified stays none)"""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "features.db")

        conn = sqlite3.connect(db_path)
        conn.execute("""
            CREATE TABLE features (
                id TEXT PRIMARY KEY,
                parent_id TEXT,
                name TEXT NOT NULL,
                description TEXT,
                status TEXT DEFAULT 'planned',
                code_symbols TEXT,
                files TEXT,
                technical_notes TEXT,
                commit_ids TEXT,
                uses TEXT,
                confidence TEXT,
                created_at TEXT,
                updated_at TEXT
            )
        """)
        conn.execute("""
            INSERT INTO features (id, name, status)
            VALUES ('test', 'Test Feature', 'done')
        """)
        conn.commit()
        conn.close()

        db = FeatureDB(db_path)
        feature = db.get_feature('test')

        assert feature['status'] == 'active'
        assert feature['being_modified'] == 'none'
        db.close()


def test_migrate_status_deleted():
    """deleted → archived"""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "features.db")

        conn = sqlite3.connect(db_path)
        conn.execute("""
            CREATE TABLE features (
                id TEXT PRIMARY KEY,
                parent_id TEXT,
                name TEXT NOT NULL,
                description TEXT,
                status TEXT DEFAULT 'planned',
                code_symbols TEXT,
                files TEXT,
                technical_notes TEXT,
                commit_ids TEXT,
                uses TEXT,
                confidence TEXT,
                created_at TEXT,
                updated_at TEXT
            )
        """)
        conn.execute("""
            INSERT INTO features (id, name, status)
            VALUES ('test', 'Test Feature', 'deleted')
        """)
        conn.commit()
        conn.close()

        db = FeatureDB(db_path)
        feature = db.get_feature('test')

        assert feature['status'] == 'archived'
        assert feature['archived_at'] is not None
        db.close()


def test_migrate_code_symbols_string_array():
    """code_symbols: ["fn1", "fn2"] → [{"name": "fn1", ...}, {"name": "fn2", ...}]"""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "features.db")

        conn = sqlite3.connect(db_path)
        conn.execute("""
            CREATE TABLE features (
                id TEXT PRIMARY KEY,
                parent_id TEXT,
                name TEXT NOT NULL,
                description TEXT,
                status TEXT DEFAULT 'planned',
                code_symbols TEXT,
                files TEXT,
                technical_notes TEXT,
                commit_ids TEXT,
                uses TEXT,
                confidence TEXT,
                created_at TEXT,
                updated_at TEXT
            )
        """)
        # Insert with old format
        old_symbols = json.dumps(["handleLogin", "validateCredentials"])
        conn.execute("""
            INSERT INTO features (id, name, code_symbols)
            VALUES ('test', 'Test Feature', ?)
        """, [old_symbols])
        conn.commit()
        conn.close()

        db = FeatureDB(db_path)
        feature = db.get_feature('test')

        symbols = json.loads(feature['code_symbols'])
        assert len(symbols) == 2
        assert symbols[0]['name'] == 'handleLogin'
        assert symbols[0]['valid'] is True
        assert symbols[1]['name'] == 'validateCredentials'
        db.close()


def test_new_columns_added():
    """Existing v2 database gets new columns added."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "features.db")

        # Create minimal v2 database
        conn = sqlite3.connect(db_path)
        conn.execute("""
            CREATE TABLE features (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                status TEXT DEFAULT 'planned'
            )
        """)
        conn.execute("INSERT INTO features (id, name) VALUES ('test', 'Test')")
        conn.commit()
        conn.close()

        # Open with FeatureDB
        db = FeatureDB(db_path)
        feature = db.get_feature('test')

        # Should have new columns with defaults
        assert 'being_modified' in feature
        assert 'important_message' in feature
        assert 'archived_at' in feature
        db.close()


V1_SCHEMA = """
CREATE TABLE features (
    id TEXT PRIMARY KEY, parent_id TEXT REFERENCES features(id), name TEXT NOT NULL,
    description TEXT, status TEXT DEFAULT 'planned', code_symbols TEXT, files TEXT,
    technical_notes TEXT, commit_ids TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE VIRTUAL TABLE features_fts USING fts5(
    id, name, description, technical_notes, content='features', content_rowid='rowid'
);
CREATE TRIGGER features_ai AFTER INSERT ON features BEGIN
    INSERT INTO features_fts(id, name, description, technical_notes)
    VALUES (new.id, new.name, new.description, new.technical_notes);
END;
CREATE TRIGGER features_ad AFTER DELETE ON features BEGIN
    INSERT INTO features_fts(features_fts, id, name, description, technical_notes)
    VALUES ('delete', old.id, old.name, old.description, old.technical_notes);
END;
CREATE TRIGGER features_au AFTER UPDATE ON features BEGIN
    INSERT INTO features_fts(features_fts, id, name, description, technical_notes)
    VALUES ('delete', old.id, old.name, old.description, old.technical_notes);
    INSERT INTO features_fts(id, name, description, technical_notes)
    VALUES (new.id, new.name, new.description, new.technical_notes);
END;
"""


def test_a_v1_map_with_fts_triggers_upgrades(tmp_path):
    """v1 maps synced keyword search with triggers; upgrading must drop them, not fail."""
    import sqlite3
    path = tmp_path / "features.db"
    conn = sqlite3.connect(path)
    conn.executescript(V1_SCHEMA)
    conn.execute("INSERT INTO features (id, name, description, status, files) VALUES "
                 "('feature-tree-core', 'Feature Tree Core', 'MCP-based feature management', 'done', '[\"feature_tree/db.py\"]')")
    conn.commit()
    conn.close()

    db = FeatureDB(str(path))
    assert db.get_feature("feature-tree-core")["status"] == "active"
    assert db.conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type = 'trigger'").fetchone()[0] == 0
    assert [r["id"] for r in db.search_features("management")] == ["feature-tree-core"]
    db.update_feature("feature-tree-core", description="Changed")
    db.add_feature(id="NEW.one", name="New")
    assert db.delete_feature("feature-tree-core")["ok"]
    db.close()


def test_a_failed_open_leaves_no_lock(tmp_path, monkeypatch):
    import sqlite3
    path = tmp_path / "features.db"
    FeatureDB(str(path)).close()

    def broken(self):
        self.conn.execute("BEGIN IMMEDIATE")
        self.conn.execute("INSERT INTO features (id, name) VALUES ('X', 'X')")
        raise sqlite3.OperationalError("SQL logic error")
    monkeypatch.setattr(FeatureDB, "_init_tables", broken)
    try:
        FeatureDB(str(path))
    except sqlite3.OperationalError:
        pass
    other = sqlite3.connect(path, timeout=1)
    other.execute("INSERT INTO features (id, name) VALUES ('Y', 'Y')")  # would raise "database is locked"
    other.commit()
    assert [r[0] for r in other.execute("SELECT id FROM features")] == ["Y"]
    other.close()
