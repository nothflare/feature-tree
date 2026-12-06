# tests/test_concurrent_writes.py
"""add and remove edit list fields safely, even with several processes writing at once."""
import json
import multiprocessing

from feature_tree import mcp_server
from feature_tree.db import FeatureDB, merge_list


def test_merge_list_keeps_order_and_skips_duplicates():
    assert merge_list("files", ["a", "b"], ["b", "c"], ["a"]) == ["b", "c"]


def test_merge_list_matches_symbols_by_name_and_location():
    current = [{"name": "f", "location": "a.ts"}, {"name": "f", "location": "b.ts"}]
    added = merge_list("code_symbols", current, ["g", {"name": "f", "location": "a.ts"}], None)
    assert added == current + [{"name": "g"}]
    assert merge_list("code_symbols", current, None, [{"name": "f", "location": "b.ts"}]) == current[:1]
    assert merge_list("code_symbols", current, None, ["f"]) == []


def test_update_tools_add_and_remove(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    mcp_server.add_feature(id="AUTH.login", name="Login", files=["a.ts"])
    mcp_server.update_feature("AUTH.login", add={"files": ["b.ts"], "uses": ["INFRA.db"]}, remove={"files": ["a.ts"]})
    out = mcp_server.get_feature("AUTH.login")
    assert "Files: b.ts" in out and "Uses: INFRA.db" in out

    mcp_server.add_workflow(id="USER.login_flow", name="Login flow", steps=["Open app"])
    mcp_server.update_workflow("USER.login_flow", add={"steps": ["Sign in"], "depends_on": ["AUTH.login"]})
    out = mcp_server.get_workflow("USER.login_flow")
    assert "2. Sign in" in out and "AUTH.login" in out

    assert "not a list field" in mcp_server.update_feature("AUTH.login", add={"name": ["x"]})


def _add_files(db_path, worker, count):
    db = FeatureDB(db_path)
    for i in range(count):
        db.update_feature("AUTH.login", add={"files": [f"w{worker}/f{i}.ts"]})
    db.close()


def test_concurrent_adds_from_several_processes_are_all_kept(tmp_path):
    db_path = str(tmp_path / "features.db")
    db = FeatureDB(db_path)
    db.add_feature(id="AUTH.login", name="Login")
    db.close()

    workers = [multiprocessing.Process(target=_add_files, args=(db_path, w, 10)) for w in range(8)]
    for p in workers:
        p.start()
    for p in workers:
        p.join(timeout=60)
        assert p.exitcode == 0

    db = FeatureDB(db_path)
    files = json.loads(db.get_feature("AUTH.login")["files"])
    db.close()
    assert len(files) == 80 and len(set(files)) == 80
