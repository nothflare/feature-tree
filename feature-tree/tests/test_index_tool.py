# tests/test_index_tool.py
"""index writes many entries in one call."""
import json

from feature_tree import mcp_server


def run(**kwargs):
    return json.loads(mcp_server.index(**kwargs))


def test_creates_features_and_workflows_together(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    out = run(
        features=[
            {"id": "AUTH.login", "name": "Login", "files": [str(tmp_path / "src/login.ts")],
             "code_symbols": [{"name": "login", "location": "src/login.ts"}], "status": "active",
             "commit_ids": ["abc123"]},
            {"id": "AUTH.session", "name": "Session", "uses": ["AUTH.login"]},
        ],
        workflows=[{"id": "USER.login_flow", "name": "Login flow", "depends_on": ["AUTH.login"],
                    "steps": ["Open the app", "Sign in"], "status": "active"}],
    )
    assert out == {"ok": True, "created": ["AUTH.login", "AUTH.session", "USER.login_flow"], "updated": []}
    feature = mcp_server.get_feature("AUTH.login")
    assert "[active]" in feature and "Files: src/login.ts" in feature
    assert "USER.login_flow [active]" in mcp_server.get_workflow("USER.login_flow")
    assert (tmp_path / ".feat-tree" / "FEATURES.md").read_text().count("AUTH.") >= 2


def test_updates_only_the_fields_given(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    run(features=[{"id": "AUTH.login", "name": "Login", "description": "Sign in", "files": ["a.ts"]}])
    out = run(features=[{"id": "AUTH.login", "technical_notes": "bcrypt", "add": {"files": ["b.ts"]}}])
    assert out["updated"] == ["AUTH.login"]
    feature = mcp_server.get_feature("AUTH.login")
    assert "Description: Sign in" in feature and "Technical notes: bcrypt" in feature
    assert "Files: a.ts, b.ts" in feature


def test_invalid_entries_are_reported_and_the_rest_written(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    out = run(features=[
        {"name": "No id"},
        {"id": "A.new"},
        {"id": "A.bad", "name": "Bad", "colour": "red"},
        {"id": "A.good", "name": "Good", "uses": ["A.missing"]},
    ])
    assert out["ok"] is False and out["created"] == ["A.good"]
    assert [e["error"] for e in out["errors"]] == ["missing id", "a new entry needs a name", "unknown fields: colour"]
    assert out["warnings"] == ["A.good: uses references unknown feature A.missing"]


def test_needs_something_to_write(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    assert run()["ok"] is False
    assert not (tmp_path / ".feat-tree").exists()


def test_a_large_batch_in_one_call(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    out = run(features=[{"id": f"MOD{i // 10}.f{i}", "name": f"Feature {i}"} for i in range(150)])
    assert len(out["created"]) == 150
    db = mcp_server.get_db()
    assert db.count_entries()["features"] == 150
    db.close()


def test_an_entry_that_fails_partway_leaves_nothing(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    out = run(features=[
        {"id": "A.half", "name": "Half", "add": {"name": ["not a list field"]}},
        {"id": "A.whole", "name": "Whole"},
    ])
    assert out["created"] == ["A.whole"]
    assert out["errors"][0]["id"] == "A.half"
    assert "not found" in mcp_server.update_feature("A.half", name="x")


def test_index_reads_a_file(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    batch = {"features": [{"id": f"BULK.f{i}", "name": f"Feature {i}", "technical_notes": "x" * 2000} for i in range(300)],
             "workflows": [{"id": "BULK.flow", "name": "Flow", "depends_on": ["BULK.f0", "BULK.f1"]}]}
    (tmp_path / "batch.json").write_text(json.dumps(batch))
    out = run(file="batch.json")
    assert len(out["created"]) == 301 and out["ok"]
    assert run(file="missing.json") == {"ok": False, "error": "missing.json not found"}
    (tmp_path / "bad.json").write_text("[1, 2]")
    assert "must hold" in run(file="bad.json")["error"]
