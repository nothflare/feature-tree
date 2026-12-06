# tests/test_links.py
"""Entries link to the chosen prototype, the build plan and pictures of the result."""
import json
import re

from feature_tree import mcp_server
from feature_tree.db import merge_list


def map_json(tmp_path):
    html = (tmp_path / ".feat-tree" / "map.html").read_text()
    return json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S).group(1))


def test_links_match_by_path():
    current = [{"kind": "prototype", "path": "a/"}]
    assert merge_list("links", current, [{"kind": "prototype", "path": "a/", "note": "v2"}], None) == \
        [{"kind": "prototype", "path": "a/", "note": "v2"}]
    assert merge_list("links", current, ["b.png"], ["a/"]) == [{"path": "b.png"}]


def test_feature_links_are_shown_and_checked(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    (tmp_path / ".work" / "html" / "map-v6").mkdir(parents=True)
    (tmp_path / ".work" / "shot.png").write_bytes(b"\x89PNG")
    mcp_server.add_feature(id="NOTES.map", name="Notes map", links=[
        {"kind": "prototype", "path": str(tmp_path / ".work/html/map-v6"), "note": "chosen design"},
    ])
    mcp_server.update_feature("NOTES.map", add={"links": [
        {"kind": "picture", "path": ".work/shot.png"}, {"kind": "plan", "path": ".work/plan.md"}]})
    out = mcp_server.get_feature("NOTES.map")
    assert "  prototype: .work/html/map-v6, chosen design" in out
    assert "  picture: .work/shot.png" in out and "(not found)" not in out.split("picture")[1].split("\n")[0]
    assert "  plan: .work/plan.md (not found)" in out

    links = map_json(tmp_path)["features"][0]["links"]
    picture = next(l for l in links if l["kind"] == "picture")
    assert picture["picture"] and picture["url"].startswith("file://")
    assert next(l for l in links if l["kind"] == "plan")["url"] is None


def test_workflow_links_and_index(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    out = json.loads(mcp_server.index(workflows=[
        {"id": "USER.note_flow", "name": "Write a note", "links": [{"kind": "prototype", "path": "https://example.com/proto"}]}]))
    assert out["created"] == ["USER.note_flow"]
    assert "  prototype: https://example.com/proto" in mcp_server.get_workflow("USER.note_flow")
    mcp_server.update_workflow("USER.note_flow", remove={"links": ["https://example.com/proto"]})
    assert "Links:" not in mcp_server.get_workflow("USER.note_flow")
