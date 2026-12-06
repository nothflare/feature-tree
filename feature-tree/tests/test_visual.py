# tests/test_visual.py
"""The visual map is written on every change and carries the whole tree."""
import json
import re

from feature_tree import mcp_server


def embedded_data(html: str) -> dict:
    raw = re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S).group(1)
    return json.loads(raw)


def test_map_is_written_on_every_change(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    mcp_server.add_feature(id="AUTH.login", name="Login", status="active")
    mcp_server.add_feature(id="AUTH.totp", name="One-time codes", uses=["AUTH.login"])
    mcp_server.add_workflow(id="USER.sign_in", name="Sign in", depends_on=["AUTH.login", "AUTH.totp"])
    data = embedded_data((tmp_path / ".feat-tree" / "map.html").read_text())
    assert data["project"] == tmp_path.name
    features = {f["id"]: f for f in data["features"]}
    assert features["AUTH.login"]["usedBy"] == ["AUTH.totp"]
    assert features["AUTH.login"]["journeys"] == ["USER.sign_in"]
    assert data["journeys"][0]["features"] == ["AUTH.login", "AUTH.totp"]


def test_map_tool_returns_the_path(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    assert mcp_server.show_map() == mcp_server.NO_TREE
    mcp_server.add_feature(id="AUTH.login", name="Login")
    out = json.loads(mcp_server.show_map())
    assert out["path"] == str(tmp_path.resolve() / ".feat-tree" / "map.html") and out["features"] == 1


def test_text_cannot_break_out_of_the_page(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    mcp_server.add_feature(id="XSS.test", name="</script><script>alert(1)</script>", description="<b>bold</b>")
    html = (tmp_path / ".feat-tree" / "map.html").read_text()
    assert "</script><script>alert(1)" not in html
    assert embedded_data(html)["features"][0]["name"] == "</script><script>alert(1)</script>"


def test_comment_and_script_text_cannot_hide_the_page(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    mcp_server.add_feature(id="XSS.comment", name="Comment", description="<!--<script>")
    html = (tmp_path / ".feat-tree" / "map.html").read_text()
    raw = re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S).group(1)
    assert "<" not in raw
    assert embedded_data(html)["features"][0]["description"] == "<!--<script>"


def test_folder_links_open_their_index_page(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    (tmp_path / "proto").mkdir()
    (tmp_path / "proto" / "index.html").write_text("<p>hi</p>")
    mcp_server.add_feature(id="AUTH.login", name="Login", links=[{"kind": "prototype", "path": "proto"}])
    link = embedded_data((tmp_path / ".feat-tree" / "map.html").read_text())["features"][0]["links"][0]
    assert link["path"] == "proto" and link["url"].endswith("/proto/index.html")


def test_page_is_one_self_contained_file(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    mcp_server.add_feature(id="AUTH.login", name="Login")
    html = (tmp_path / ".feat-tree" / "map.html").read_text()
    assert "__DATA__" not in html and "__TITLE__" not in html
    assert "<script src" not in html and "<link" not in html and "@import" not in html
    assert not re.search(r"""(src|href)=["']https?:""", html)
    for part in ('id="nav"', 'id="sheet"', 'id="reader"', 'id="q"'):
        assert part in html


def test_stale_entries_are_marked_in_the_data(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    mcp_server.add_feature(id="AUTH.login", name="Login", files=["src/gone.ts"])
    data = embedded_data((tmp_path / ".feat-tree" / "map.html").read_text())
    assert data["features"][0]["stale"] == ["missing src/gone.ts"]
