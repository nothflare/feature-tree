# feature_tree/mcp_server.py
#!/usr/bin/env python
"""Feature Tree MCP Server"""

import json
import os
import time
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from feature_tree.db import FeatureDB
from feature_tree.markdown import generate_features_markdown, generate_workflows_markdown
from feature_tree import embeddings
from feature_tree import repo
from feature_tree.freshness import Checker, head_commit
from feature_tree.visual import map_data, render_map
from feature_tree import lanes as lane_reader


SERVER_INSTRUCTIONS = """
# Feature Tree

Feature Tree connects human intent to code. Workflows are user journeys (broad context). Features are atomic code units (focused context). Both persist across sessions in the project's `.feat-tree/` folder.

## What to record

Feature Tree records what has converged, so agents don't have to rediscover it.

- When a direction is chosen, add it as a `planned` feature or workflow, described by that direction, and link the chosen prototype with `links`.
- When an implementation run is done and its checks pass, record the files, code symbols and dependencies, set the status to `active`, and link the build plan and pictures of the result.
- Don't record prototypes' details, design alternatives or work in progress. They change too fast; keep them in the conversation and the briefs. Who is changing what is read from git (`lanes`), so it needs no recording.

## Working with it

- Search before implementing: `search_workflows` for the journey, then `search_features`. Semantic search finds related concepts, not just keywords: "auth" finds login, session and credentials.
- Before changing something, use `get_workflow` and `get_feature` to see what depends on it.
- When a design is approved, add its features as `planned` first, then the workflows that depend on them.
- After implementing, record the files, code symbols and dependencies with `update_feature`, and set the status to `active`.
- To write many entries at once, for example when mapping a codebase or recording a run that touched several features, use `index` with a list instead of one call per entry.
- `.feat-tree/map.html` is a visual map for the user, rewritten on every change. `map` returns its path; open it in a browser when the user wants to see the map.
- `get_feature` and search say when an entry may be stale (a file missing, a symbol not found, or files changed since the entry was written) and when its code is only on other branches. After confirming an entry still matches the code, call `update_feature(id, checked=True)`.
- Every git worktree of a repository shares the main checkout's map, and paths are stored relative to the project, so agents in different worktrees write to one map.
- Who is changing what is read from git, not recorded: `lanes` shows each worktree's branch, its latest commit and the features its changed files belong to, and flags features changed in more than one lane. `get_feature` and search show the lanes changing an entry. Check before starting work that might overlap another lane.

## Projects without a feature tree

In a project without a feature tree, the search and get tools say so and create nothing. The same goes for an empty one. Tell the user once and offer a way to fill it: `/feature-tree:bootstrap` maps an existing codebase, and `/feature-tree:brainstorm` designs a new project or feature. Only add entries there if the user agrees, because `add_feature` and `add_workflow` create the feature tree.

## Features

Atomic, implementable code units, not categories.

| Bad | Good |
|-----|------|
| "User Authentication" (category) | AUTH.login, AUTH.register, AUTH.password_reset |
| "Database" (too broad) | INFRA.database, INFRA.migrations |

Shared infrastructure uses `INFRA.*` IDs. Features declare what they depend on with `uses`, for example `uses=["INFRA.database", "INFRA.rate_limiter"]`.

`code_symbols` is a list of objects such as `[{"name": "handleLogin", "location": "src/auth/login.ts"}]`. The location is a file path without line numbers, because line numbers go stale.

## IDs

Use `CATEGORY.name`: features like `AUTH.login`, infrastructure like `INFRA.logger`, workflows like `USER_ONBOARDING.signup`. Use `parent_id` for hierarchy: `AUTH` is the parent of `AUTH.login`.

## Workflows

User journeys that compose features through `depends_on`. `get_workflow` shows which of those features are ready and which are still planned.

## Field definitions

Features:
- `description`: what it does, for a non-technical reader (explain it to a YC partner)
- `technical_notes`: how it works and its gotchas, for a developer

Workflows:
- `description`: what the journey is, for a non-technical reader
- `purpose`: the technical goal, why it exists in the system
- `steps`: the actual flow in plain language, like a walkthrough

## Updating lists

Passing a list field such as `files` replaces the whole list. To add or remove items without replacing the rest, use `add` and `remove`, for example `update_feature(id, add={"files": ["src/auth/totp.ts"]})`. These are safe when several agents update the same entry at once.

## Status

| Status | Meaning | What you can do |
|--------|---------|-----------------|
| `planned` | Designed, not in code | Don't depend on it yet. Implement it first. |
| `active` | Implemented and working | Safe to use and depend on |
| `archived` | Deprecated or removed | Don't use it. Update things that depend on it. |

A workflow is blocked while any feature it depends on is `planned`, and broken if one is `archived`.

## Unfinished work

`being_modified` (building, refactoring, fixing or extending) marks a feature whose work isn't finished, so the next session or agent knows to continue it. Set it back to `none` when the work is done. `important_message` is a note for whoever works on the feature next.
"""

_embed_worker_started = False


def _ensure_embed_worker():
    """Start the background embedding worker for this project, if a key is set.

    On start, the worker also queues every item missing from the current
    model's index, so a new key or model fills the index without other steps.
    """
    global _embed_worker_started
    if _embed_worker_started or not embeddings.get_embedding_config().get("api_key"):
        return
    db_path = get_feat_tree_dir()

    def on_status(item_type: str, item_id: str, status: dict):
        # The worker runs in its own thread, so open a connection to this project's database.
        db = FeatureDB(str(db_path / "features.db"))
        try:
            status_json = json.dumps(status)
            if item_type == "feature":
                db.update_feature(item_id, embedding_status=status_json)
            else:
                db.update_workflow(item_id, embedding_status=status_json)
        except Exception:
            pass  # Best effort - don't crash the worker
        finally:
            db.close()

    embeddings.start_embed_worker(db_path, on_status)
    _embed_worker_started = True


def session_dir() -> Path:
    """The folder this session works in.

    Claude Code starts one server per session and sets CLAUDE_PROJECT_DIR to
    that session's project. Other MCP clients fall back to the working directory.
    """
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR")
    return Path(project_dir) if project_dir else Path(os.getcwd())


def get_project_root() -> Path:
    """The folder whose .feat-tree holds the map. In a git worktree, the main checkout's."""
    return repo.map_root(session_dir())


def _paths(paths: list[str] | None) -> list[str] | None:
    """Paths relative to the project, whichever worktree they were given in."""
    if paths is None:
        return None
    return [repo.project_relative(p, session_dir()) for p in paths]


def _symbols(symbols: list | None) -> list | None:
    if symbols is None:
        return None
    result = []
    for sym in symbols:
        if isinstance(sym, dict) and sym.get("location"):
            sym = {**sym, "location": repo.project_relative(sym["location"], session_dir())}
        result.append(sym)
    return result


LANES_TTL = 20  # seconds between reads of the worktrees
_lanes_cache: dict = {"at": 0.0, "dir": None, "lanes": []}


def _lanes(db: FeatureDB | None) -> list:
    """Lanes (other git worktrees) with the features each is changing. Read from git, not recorded."""
    folder = str(session_dir())
    if _lanes_cache["dir"] != folder or time.time() - _lanes_cache["at"] > LANES_TTL:
        _lanes_cache.update(at=time.time(), dir=folder, lanes=lane_reader.read_lanes(folder))
    features = [dict(r) for r in db.conn.execute("SELECT id, status, files, code_symbols FROM features")] if db else []
    return lane_reader.attach_features(_lanes_cache["lanes"], features)


def _lane_line(found: list, feature_id: str) -> str | None:
    now = time.time()
    in_progress, parked, _ = lane_reader.sort_out(found, now)
    parts = []
    for lane in lane_reader.changing(found, feature_id):
        when = lane_reader.ago(now - lane.last_active) if lane.last_active else "no activity"
        parts.append(f"{lane.branch} ({'parked, ' if lane in parked else ''}last active {when})")
    return "Being changed in: " + ", ".join(parts) if parts else None


CODE_FIELDS = {"files", "code_symbols"}


def _touches_code(fields: dict | None, add: dict | None = None, remove: dict | None = None) -> bool:
    """Whether a write records files or symbols, which makes it the entry's new checked commit."""
    keys = set(fields or {}) | set(add or {}) | set(remove or {})
    return bool(keys & CODE_FIELDS)


def _checker() -> Checker:
    """Checks entries against the code in this session's checkout."""
    return Checker(session_dir())


def _heading(entry: dict) -> str:
    """"ID [status]", plus the unfinished-work marker when there is one."""
    unfinished = entry.get("being_modified")
    marker = f" [{unfinished}]" if unfinished and unfinished != "none" else ""
    return f"{entry['id']} [{entry.get('status') or 'planned'}]{marker}"


def _freshness_lines(feature: dict, checker: Checker) -> list[str]:
    if not json.loads(feature.get("files") or "[]") and not json.loads(feature.get("code_symbols") or "[]"):
        return []
    problems, elsewhere = checker.check(feature)
    lines = [f"Not in this checkout yet, {note}" for note in elsewhere]
    if problems:
        return ["⚠ May be stale: " + "; ".join(problems)] + lines
    commit = feature.get("written_commit")
    since = f", no changes since {commit[:7]}" if commit else ""
    found = "files and symbols found" if not elsewhere else "the rest found"
    return [f"Checked: {found}{since}"] + lines


def _links(links: list | None) -> list | None:
    """Links to prototypes, plans and pictures, with paths relative to the project."""
    if links is None:
        return None
    result = []
    for link in links:
        link = {"path": link} if isinstance(link, str) else dict(link)
        path = link.get("path", "")
        if path and "://" not in path:
            link["path"] = repo.project_relative(path, session_dir())
        result.append(link)
    return result


def _link_path(path: str) -> Path | None:
    """Where a linked file is on disk: in this checkout, or else in the main checkout."""
    if "://" in path:
        return None
    for base in (session_dir(), get_project_root()):
        candidate = Path(path) if Path(path).is_absolute() else base / path
        if candidate.exists():
            return candidate
    return None


def _link_lines(entry: dict) -> list[str]:
    links = json.loads(entry.get("links") or "[]")
    if not links:
        return []
    lines = ["Links:"]
    for link in links:
        missing = "" if "://" in link.get("path", "") or _link_path(link.get("path", "")) else " (not found)"
        note = f", {link['note']}" if link.get("note") else ""
        lines.append(f"  {link.get('kind', 'link')}: {link.get('path')}{note}{missing}")
    return lines


def _list_edits(edits: dict | None) -> dict | None:
    """Apply path handling to the files, code_symbols and links in add or remove."""
    if not edits:
        return edits
    edits = dict(edits)
    if isinstance(edits.get("files"), list):
        edits["files"] = _paths(edits["files"])
    if isinstance(edits.get("code_symbols"), list):
        edits["code_symbols"] = _symbols(edits["code_symbols"])
    if isinstance(edits.get("links"), list):
        edits["links"] = _links(edits["links"])
    return edits


mcp = FastMCP(
    "feature-tree",
    instructions=SERVER_INSTRUCTIONS
)


def get_feat_tree_dir() -> Path:
    """Get the .feat-tree directory, creating if needed."""
    feat_tree_dir = get_project_root() / ".feat-tree"
    feat_tree_dir.mkdir(exist_ok=True)
    return feat_tree_dir


def get_db() -> FeatureDB:
    """Open the project's feature tree, creating it if it doesn't exist."""
    db_path = get_feat_tree_dir() / "features.db"
    return FeatureDB(str(db_path))


def tree_exists() -> bool:
    """Whether this project has a feature tree. Read-only tools don't create one."""
    return (get_project_root() / ".feat-tree" / "features.db").exists()


NO_TREE = (
    "This project has no feature tree. If the user wants one, /feature-tree:bootstrap maps an "
    "existing codebase and /feature-tree:brainstorm designs a new project or feature. "
    "add_feature and add_workflow create the feature tree."
)

EMPTY_TREE_NOTE = (
    "The feature tree is empty. /feature-tree:bootstrap maps an existing codebase and "
    "/feature-tree:brainstorm designs a new project or feature.\n"
)


def _snippet(text: str, limit: int = 150) -> str:
    """The start of a description, for search results."""
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _search_notes(db: FeatureDB, kind: str, semantic_error: str | None) -> str:
    """Lines to put before search results.

    They say when the tree is empty, when semantic search is off or failed, and
    when the semantic index doesn't cover every entry yet.
    """
    counts = db.count_entries()
    if counts["features"] == 0 and counts["workflows"] == 0:
        return EMPTY_TREE_NOTE + _keyword_only_note()
    if not embeddings.get_embedding_config().get("api_key"):
        return _keyword_only_note()
    if semantic_error:
        return f"Keyword matches only: semantic search failed ({semantic_error}).\n"
    indexed = embeddings.index_count(kind, get_feat_tree_dir())
    if indexed is not None and indexed < counts[kind]:
        return (
            f"The semantic index covers {indexed} of {counts[kind]} {kind} so far. "
            "The rest are still being embedded and only show up through keyword matches.\n"
        )
    return ""


def regenerate_markdown():
    db = get_db()
    feat_tree_dir = get_feat_tree_dir()

    # Generate FEATURES.md
    features_md = generate_features_markdown(db)
    (feat_tree_dir / "FEATURES.md").write_text(features_md, encoding="utf-8")

    # Generate WORKFLOWS.md
    workflows_md = generate_workflows_markdown(db)
    (feat_tree_dir / "WORKFLOWS.md").write_text(workflows_md, encoding="utf-8")

    # Generate the visual map
    write_map(db)

    db.close()


def write_map(db: FeatureDB) -> Path:
    """Write .feat-tree/map.html. Written to a temporary file first, so a browser never reads half."""
    path = get_feat_tree_dir() / "map.html"
    data = map_data(db, _checker(), get_project_root().name, link_path=_link_path, lanes=_lanes(db))
    tmp = path.with_suffix(".html.tmp")
    tmp.write_text(render_map(data), encoding="utf-8")
    tmp.replace(path)
    return path


def _keyword_only_note() -> str:
    """A first line for search results when semantic search is off, else ""."""
    if embeddings.get_embedding_config().get("api_key"):
        return ""
    return (
        "Keyword matches only: semantic search is off because no embedding API key is set. "
        "The user can set one with /plugin configure feature-tree@feature-tree.\n"
    )


@mcp.tool()
def resync_fts() -> str:
    """Rebuild FTS search index. Use if file/symbol search returns empty results."""
    if not tree_exists():
        return NO_TREE
    db = get_db()
    try:
        db._resync_all_fts()
        db.conn.commit()
        return '{"ok":true,"message":"FTS index rebuilt"}'
    finally:
        db.close()


@mcp.tool()
def search_features(query: str) -> str:
    """Find features by concept, not just keyword. "auth" finds login, session, credentials.

    When: BEFORE implementing anything. Prevents duplicates, finds existing solutions.
    Returns: id, name, status, parent_id, the start of the description, uses_count."""
    if not tree_exists():
        return NO_TREE
    _ensure_embed_worker()
    db = get_db()
    try:
        db_path = get_feat_tree_dir()

        # Semantic search first (top 10) - wrapped in try/except for robustness
        semantic_error = None
        try:
            semantic_ids = embeddings.search_features_semantic(query, db_path, n_results=10)
        except embeddings.SemanticSearchUnavailable as e:
            semantic_ids, semantic_error = [], str(e)
        except Exception as e:
            semantic_ids, semantic_error = [], f"unexpected error {type(e).__name__}"

        # FTS search (top 10)
        fts_results = db.search_features(query)
        fts_ids = [r["id"] for r in fts_results[:10]]

        # Merge: semantic first, then FTS additions (deduplicated)
        seen = set()
        merged_ids = []
        for fid in semantic_ids + fts_ids:
            if fid not in seen:
                seen.add(fid)
                merged_ids.append(fid)

        # Load features and trim to essential fields
        trimmed = []
        checker = _checker()
        found_lanes = _lanes(db)
        tracks = {l.base for l in found_lanes}
        recent = [l for l in lane_reader.sort_out(found_lanes, time.time())[0] if l.branch not in tracks]
        for fid in merged_ids[:10]:
            r = db.get_feature(fid)
            if r:
                item = {"id": r["id"], "name": r["name"], "status": r["status"], "parent_id": r.get("parent_id")}
                if r.get("description"):
                    item["description"] = _snippet(r["description"])
                if r.get("uses"):
                    uses_list = json.loads(r["uses"])
                    if uses_list:
                        item["uses_count"] = len(uses_list)
                if r.get("confidence"):
                    item["confidence"] = r["confidence"]
                problems, _, branches = checker.check_detail(r)
                if problems:
                    item["may_be_stale"] = "; ".join(problems)
                if branches:
                    # get_feature has the full detail; one word keeps results readable.
                    item["only_on_branch"] = branches[0]
                changing = [l.branch for l in recent if fid in l.features]
                if changing:
                    item["changing_in"] = changing
                trimmed.append(item)

        return _search_notes(db, "features", semantic_error) + json.dumps(trimmed, ensure_ascii=False)
    finally:
        db.close()


@mcp.tool()
def add_feature(
    id: str,
    name: str,
    parent_id: str | None = None,
    description: str | None = None,
    technical_notes: str | None = None,
    status: str = "planned",
    being_modified: str = "none",
    important_message: str | None = None,
    files: list[str] | None = None,
    code_symbols: list[dict] | None = None,
    uses: list[str] | None = None,
    confidence: str | None = None,
    links: list[dict] | None = None,
) -> str:
    """Create a new feature. Record what you're building.

    When: a design is approved (status planned), or you implemented something that has no entry yet.
    Fields: description (YC partner), technical_notes (developer), files, code_symbols, uses.
    code_symbols format: [{"name": ..., "location": <file path>}]
    links: the chosen prototype, the build plan, pictures of the result, as
    [{"kind": "prototype" | "plan" | "picture" | "doc", "path": ..., "note": ...}]"""
    db = get_db()
    try:
        if db.get_feature(id):
            return json.dumps({"ok": False, "error": f"{id} already exists. Use update_feature to change it."})

        # Validate uses references
        warnings = []
        if uses:
            for ref_id in uses:
                if not db.get_feature(ref_id):
                    warnings.append(f"uses references non-existent feature '{ref_id}'")

        feature = db.add_feature(
            id=id, name=name, parent_id=parent_id, description=description,
            technical_notes=technical_notes, status=status, being_modified=being_modified,
            important_message=important_message, files=_paths(files), code_symbols=_symbols(code_symbols),
            uses=uses, confidence=confidence,
            written_commit=head_commit(session_dir()) if (files or code_symbols) else None,
        )
        if links:
            db.update_feature(id, links=_links(links))
        regenerate_markdown()

        # Queue for background embedding (non-blocking, persistent)
        _ensure_embed_worker()
        if embeddings.queue_embed_feature(db, id):
            db.update_feature(id, embedding_status=json.dumps({"status": "pending"}))

        result = {"ok": True}
        if warnings:
            result["warnings"] = warnings
        return json.dumps(result)
    finally:
        db.close()


@mcp.tool()
def update_feature(
    id: str,
    name: str | None = None,
    description: str | None = None,
    technical_notes: str | None = None,
    status: str | None = None,
    being_modified: str | None = None,
    important_message: str | None = None,
    files: list[str] | None = None,
    code_symbols: list[dict] | None = None,
    uses: list[str] | None = None,
    confidence: str | None = None,
    commit_ids: list[str] | None = None,
    links: list[dict] | None = None,
    add: dict[str, list] | None = None,
    remove: dict[str, list] | None = None,
    checked: bool = False,
) -> str:
    """Update a feature. A list field passed directly replaces the whole list.

    When: AFTER implementing, to record files and symbols. To mark unfinished work, set being_modified.
    add / remove: add items to, or remove them from, files, code_symbols, uses, commit_ids or links
    without replacing the rest, e.g. add={"files": ["src/a.ts"]}. Safe when several agents update at once.
    links: [{"kind": "prototype" | "plan" | "picture" | "doc", "path": ..., "note": ...}]; links match by path.
    important_message: sticky note for next Claude session.
    checked: true after confirming the files and symbols still match the code; clears a stale mark.
    Call with just id (no other params) to retry failed embedding."""
    if not tree_exists():
        return NO_TREE
    db = get_db()
    try:
        if not db.get_feature(id):
            return json.dumps({"ok": False, "error": f"{id} not found. Use add_feature to create it."})

        fields = {}
        if name is not None:
            fields["name"] = name
        if description is not None:
            fields["description"] = description
        if technical_notes is not None:
            fields["technical_notes"] = technical_notes
        if status is not None:
            fields["status"] = status
        if being_modified is not None:
            fields["being_modified"] = being_modified
        if important_message is not None:
            fields["important_message"] = important_message
        if files is not None:
            fields["files"] = _paths(files)
        if code_symbols is not None:
            fields["code_symbols"] = _symbols(code_symbols)
        if uses is not None:
            fields["uses"] = uses
        if confidence is not None:
            fields["confidence"] = confidence
        if commit_ids is not None:
            fields["commit_ids"] = commit_ids
        if links is not None:
            fields["links"] = _links(links)

        if checked or _touches_code(fields, add, remove):
            fields["written_commit"] = head_commit(session_dir())

        # No params = retry embedding
        if not fields and not add and not remove:
            feature = db.get_feature(id)
            if feature:
                _ensure_embed_worker()
                if embeddings.queue_embed_feature(db, id):
                    db.update_feature(id, embedding_status=json.dumps({"status": "pending"}))
                    return '{"ok":true,"message":"embedding queued"}'
            return '{"ok":true}'

        try:
            updated = db.update_feature(id, add=_list_edits(add), remove=_list_edits(remove), **fields)
        except ValueError as e:
            return json.dumps({"ok": False, "error": str(e)})
        regenerate_markdown()

        # Re-embed if any searchable text changed
        text_fields = {"name", "description", "technical_notes", "files", "code_symbols", "uses"}
        changed = fields.keys() | (add or {}).keys() | (remove or {}).keys()
        if updated and changed & text_fields:
            _ensure_embed_worker()
            if embeddings.queue_embed_feature(db, id):
                db.update_feature(id, embedding_status=json.dumps({"status": "pending"}))

        return '{"ok":true}'
    finally:
        db.close()


@mcp.tool()
def get_feature(id: str) -> str:
    """Full context for a feature: files, symbols, what it uses, what uses IT, linked workflows.

    When: AFTER search to zoom in. BEFORE modifying to see impact.
    Returns: status, files, symbols, uses, used_by, linked_workflows."""
    if not tree_exists():
        return NO_TREE
    db = get_db()
    try:
        f = db.get_feature(id)
        if not f:
            return '{"ok":false,"error":"not found"}'

        # Get relationships
        used_by = db.get_features_using(id)
        workflows = db.get_workflows_for_feature(id)
        uses_ids = json.loads(f.get("uses") or "[]")

        # Build compact output
        lines = [_heading(f), f["name"]]

        if f.get("important_message"):
            lines.append(f"⚠️ {f['important_message']}")

        lines.append("")

        if f.get("confidence"):
            lines.append(f"Confidence: {f['confidence']}")

        files = json.loads(f.get("files") or "[]")
        lines.append(f"Files: {', '.join(files) if files else 'none'}")

        # Symbols with the file they live in; use search tools for line numbers
        symbols = json.loads(f.get("code_symbols") or "[]")
        if symbols:
            symbol_strs = []
            for sym in symbols:
                if isinstance(sym, dict):
                    name = sym.get("name", "?")
                    symbol_strs.append(f"{name} ({sym['location']})" if sym.get("location") else name)
                else:
                    symbol_strs.append(str(sym))
            lines.append(f"Symbols: {', '.join(symbol_strs)}")
        else:
            lines.append("Symbols: none")

        lines.extend(_freshness_lines(f, _checker()))
        lane_line = _lane_line(_lanes(db), f["id"])
        if lane_line:
            lines.append(lane_line)
        lines.extend(_link_lines(f))

        lines.append("")

        # Dependencies
        lines.append(f"Uses: {', '.join(uses_ids) if uses_ids else 'none'}")
        used_by_ids = [ub["id"] for ub in used_by]
        lines.append(f"Used by ({len(used_by_ids)}): {', '.join(used_by_ids)}")
        workflow_ids = [w["id"] for w in workflows]
        lines.append(f"Workflows ({len(workflow_ids)}): {', '.join(workflow_ids)}")

        lines.append("")

        # Summaries
        if f.get("description"):
            lines.append(f"Description: {f['description']}")
        if f.get("technical_notes"):
            lines.append(f"Technical notes: {f['technical_notes']}")

        lines.append("")

        # Embedding status
        embed_status = f.get("embedding_status")
        if embed_status:
            try:
                es = json.loads(embed_status)
                if es.get("status") == "success":
                    lines.append("Embedding: ✓")
                elif es.get("status") == "pending":
                    lines.append("Embedding: ⏳ pending")
                elif es.get("status") == "retrying":
                    lines.append(f"Embedding: ⏳ retrying (attempt {es.get('attempt', '?')})")
                elif es.get("status") == "failed_will_retry":
                    lines.append("Embedding: ⏸ will retry on restart")
                else:
                    attempts = es.get("attempts", "")
                    attempts_str = f" after {attempts} attempts" if attempts else ""
                    lines.append(f"Embedding: ✗ ({es.get('error', 'failed')}{attempts_str})")
            except json.JSONDecodeError:
                lines.append("Embedding: ?")
        else:
            lines.append("Embedding: not indexed")

        return "\n".join(lines)
    finally:
        db.close()


@mcp.tool()
def delete_feature(id: str) -> str:
    """Remove a feature. Planned → hard delete. Active → archived (recoverable).

    When: AFTER deleting the code. Check what depends on it first."""
    if not tree_exists():
        return NO_TREE
    db = get_db()
    try:
        result = db.delete_feature(id)
        if result.get("ok"):
            regenerate_markdown()
            # Remove from embeddings index
            embeddings.delete_feature_embedding(id, get_feat_tree_dir())
        return json.dumps(result)
    finally:
        db.close()


# ==================== WORKFLOWS ====================

@mcp.tool()
def search_workflows(query: str) -> str:
    """Find user journeys. One workflow often has all context needed for a task.

    When: START HERE for broad context. Workflows → Features → Code.
    Returns: id, name, status, parent_id, the start of the description."""
    if not tree_exists():
        return NO_TREE
    _ensure_embed_worker()
    db = get_db()
    try:
        db_path = get_feat_tree_dir()

        # Semantic search first - wrapped in try/except for robustness
        semantic_error = None
        try:
            semantic_ids = embeddings.search_workflows_semantic(query, db_path, n_results=10)
        except embeddings.SemanticSearchUnavailable as e:
            semantic_ids, semantic_error = [], str(e)
        except Exception as e:
            semantic_ids, semantic_error = [], f"unexpected error {type(e).__name__}"

        # FTS search
        fts_results = db.search_workflows(query)
        fts_ids = [r["id"] for r in fts_results[:10]]

        # Merge deduplicated
        seen = set()
        merged_ids = []
        for wid in semantic_ids + fts_ids:
            if wid not in seen:
                seen.add(wid)
                merged_ids.append(wid)

        trimmed = []
        for wid in merged_ids[:10]:
            r = db.get_workflow(wid)
            if r:
                item = {"id": r["id"], "name": r["name"], "status": r["status"], "parent_id": r.get("parent_id")}
                if r.get("description"):
                    item["description"] = _snippet(r["description"])
                if r.get("confidence"):
                    item["confidence"] = r["confidence"]
                trimmed.append(item)

        return _search_notes(db, "workflows", semantic_error) + json.dumps(trimmed, ensure_ascii=False)
    finally:
        db.close()


@mcp.tool()
def add_workflow(
    id: str,
    name: str,
    parent_id: str | None = None,
    description: str | None = None,
    purpose: str | None = None,
    depends_on: list[str] | None = None,
    mermaid: str | None = None,
    confidence: str | None = None,
    being_modified: str = "none",
    important_message: str | None = None,
    steps: list[str] | None = None,
    links: list[dict] | None = None,
) -> str:
    """Create a user journey. Workflows compose features into experiences.

    When: a design is approved, after adding the features it depends on.
    Fields: description (YC partner), purpose (technical), steps (walkthrough), depends_on (feature IDs)."""
    db = get_db()
    try:
        if db.get_workflow(id):
            return json.dumps({"ok": False, "error": f"{id} already exists. Use update_workflow to change it."})

        # Validate depends_on references
        warnings = []
        if depends_on:
            for ref_id in depends_on:
                if not db.get_feature(ref_id):
                    warnings.append(f"depends_on references non-existent feature '{ref_id}'")

        db.add_workflow(
            id=id, name=name, parent_id=parent_id,
            description=description, purpose=purpose,
            depends_on=depends_on, mermaid=mermaid,
            confidence=confidence, being_modified=being_modified,
            important_message=important_message, steps=steps
        )
        if links:
            db.update_workflow(id, links=_links(links))
        regenerate_markdown()

        # Queue for background embedding (non-blocking, persistent)
        _ensure_embed_worker()
        if embeddings.queue_embed_workflow(db, id):
            db.update_workflow(id, embedding_status=json.dumps({"status": "pending"}))

        result = {"ok": True}
        if warnings:
            result["warnings"] = warnings
        return json.dumps(result)
    finally:
        db.close()


@mcp.tool()
def get_workflow(id: str) -> str:
    """Atomic documentation for a user journey. Steps, purpose, which features are ready vs blocked.

    When: AFTER search to get full journey context.
    Returns: description, purpose, steps, linked_features with status."""
    if not tree_exists():
        return NO_TREE
    db = get_db()
    try:
        w = db.get_workflow(id)
        if not w:
            return '{"ok":false,"error":"not found"}'

        # Build compact output like get_feature()
        lines = [_heading(w), w["name"]]

        if w.get("important_message"):
            lines.append(f"⚠️ {w['important_message']}")

        lines.append("")

        # Description and purpose
        if w.get("description"):
            lines.append(f"Description: {w['description']}")
        if w.get("purpose"):
            lines.append(f"Purpose: {w['purpose']}")

        # Steps
        steps = json.loads(w.get("steps") or "[]")
        if steps:
            lines.append("")
            lines.append("Steps:")
            for i, step in enumerate(steps, 1):
                lines.append(f"  {i}. {step}")

        lines.append("")

        link_lines = _link_lines(w)
        if link_lines:
            lines.extend(link_lines + [""])

        # Depends on with status indicators
        features = db.get_features_for_workflow(id)
        depends_ids = json.loads(w.get("depends_on") or "[]")
        if depends_ids:
            lines.append(f"Depends on ({len(depends_ids)}):")
            feature_map = {f["id"]: f for f in features}
            for fid in depends_ids:
                f = feature_map.get(fid)
                if f:
                    status = f.get("status", "planned")
                    icon = "✓" if status == "active" else "○" if status == "planned" else "✗"
                    lines.append(f"  {icon} {fid} [{status}]")
                else:
                    lines.append(f"  ? {fid} [not found]")
        else:
            lines.append("Depends on: none")

        lines.append("")

        # Embedding status
        embed_status = w.get("embedding_status")
        if embed_status:
            try:
                es = json.loads(embed_status)
                if es.get("status") == "success":
                    lines.append("Embedding: ✓")
                elif es.get("status") == "pending":
                    lines.append("Embedding: ⏳ pending")
                elif es.get("status") == "retrying":
                    lines.append(f"Embedding: ⏳ retrying (attempt {es.get('attempt', '?')})")
                elif es.get("status") == "failed_will_retry":
                    lines.append("Embedding: ⏸ will retry on restart")
                else:
                    attempts = es.get("attempts", "")
                    attempts_str = f" after {attempts} attempts" if attempts else ""
                    lines.append(f"Embedding: ✗ ({es.get('error', 'failed')}{attempts_str})")
            except json.JSONDecodeError:
                lines.append("Embedding: ?")
        else:
            lines.append("Embedding: not indexed")

        return "\n".join(lines)
    finally:
        db.close()


@mcp.tool()
def update_workflow(
    id: str,
    status: str | None = None,
    depends_on: list[str] | None = None,
    mermaid: str | None = None,
    description: str | None = None,
    purpose: str | None = None,
    confidence: str | None = None,
    being_modified: str | None = None,
    important_message: str | None = None,
    steps: list[str] | None = None,
    links: list[dict] | None = None,
    add: dict[str, list] | None = None,
    remove: dict[str, list] | None = None,
) -> str:
    """Update a workflow. A list field passed directly replaces the whole list.

    When: Refining flows, updating dependencies.
    add / remove: add items to, or remove them from, depends_on, steps or links without replacing the rest,
    e.g. add={"depends_on": ["AUTH.totp"]}. Safe when several agents update at once.
    Call with just id (no other params) to retry failed embedding."""
    if not tree_exists():
        return NO_TREE
    db = get_db()
    try:
        if not db.get_workflow(id):
            return json.dumps({"ok": False, "error": f"{id} not found. Use add_workflow to create it."})

        fields = {}
        if status is not None:
            fields["status"] = status
        if depends_on is not None:
            fields["depends_on"] = depends_on
        if mermaid is not None:
            fields["mermaid"] = mermaid
        if description is not None:
            fields["description"] = description
        if purpose is not None:
            fields["purpose"] = purpose
        if confidence is not None:
            fields["confidence"] = confidence
        if being_modified is not None:
            fields["being_modified"] = being_modified
        if important_message is not None:
            fields["important_message"] = important_message
        if steps is not None:
            fields["steps"] = steps
        if links is not None:
            fields["links"] = _links(links)

        # No params = retry embedding
        if not fields and not add and not remove:
            workflow = db.get_workflow(id)
            if workflow:
                _ensure_embed_worker()
                if embeddings.queue_embed_workflow(db, id):
                    db.update_workflow(id, embedding_status=json.dumps({"status": "pending"}))
                    return '{"ok":true,"message":"embedding queued"}'
            return '{"ok":true}'

        try:
            updated = db.update_workflow(id, add=_list_edits(add), remove=_list_edits(remove), **fields)
        except ValueError as e:
            return json.dumps({"ok": False, "error": str(e)})
        regenerate_markdown()

        # Re-embed if searchable text changed
        text_fields = {"name", "description", "purpose", "depends_on", "steps"}
        changed = fields.keys() | (add or {}).keys() | (remove or {}).keys()
        if updated and changed & text_fields:
            _ensure_embed_worker()
            if embeddings.queue_embed_workflow(db, id):
                db.update_workflow(id, embedding_status=json.dumps({"status": "pending"}))

        return '{"ok":true}'
    finally:
        db.close()


@mcp.tool()
def delete_workflow(id: str) -> str:
    """Remove a workflow. Planned → hard delete. Active → archived (recoverable).

    When: Flow no longer exists or is deprecated."""
    if not tree_exists():
        return NO_TREE
    db = get_db()
    try:
        result = db.delete_workflow(id)
        if result.get("ok"):
            regenerate_markdown()
            embeddings.delete_workflow_embedding(id, get_feat_tree_dir())
        return json.dumps(result)
    finally:
        db.close()


@mcp.tool()
def index(features: list[dict] | None = None, workflows: list[dict] | None = None,
          file: str | None = None) -> str:
    """Create or update many features and workflows in one call and one transaction.

    When: mapping a codebase, or recording an implementation run that touched several entries.
    Each entry has the fields of add_feature / add_workflow and needs an "id"; a new entry also
    needs a "name". An existing entry is updated with only the fields given. A list field given
    directly replaces the list; use "add" / "remove" inside an entry to edit lists.
    Features are written first, so workflows can depend on features from the same call.
    An invalid entry is skipped and reported; the rest are written.
    file: a JSON file with {"features": [...], "workflows": [...]}, for batches too large to pass
    in a call; a path relative to the project, or absolute. Its entries are added to any given here.
    A feature entry with "checked": true confirms it still matches the code and clears a stale mark.
    Returns: created and updated IDs, errors, and warnings about references to unknown IDs."""
    features, workflows = list(features or []), list(workflows or [])
    if file:
        path = Path(file).expanduser()
        if not path.is_absolute():
            path = next((base / file for base in (session_dir(), get_project_root()) if (base / file).exists()),
                        session_dir() / file)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return json.dumps({"ok": False, "error": f"{file} not found"})
        except (OSError, ValueError) as e:
            return json.dumps({"ok": False, "error": f"{file} could not be read as JSON: {e}"})
        if not isinstance(payload, dict) or not isinstance(payload.get("features", []), list) \
                or not isinstance(payload.get("workflows", []), list):
            return json.dumps({"ok": False, "error": f'{file} must hold {{"features": [...], "workflows": [...]}}'})
        features += payload.get("features", [])
        workflows += payload.get("workflows", [])
    if not features and not workflows:
        return json.dumps({"ok": False, "error": "Give a list of features or workflows."})

    head = head_commit(session_dir())
    prepared = []
    for entry in features:
        entry = dict(entry)
        if isinstance(entry.get("files"), list):
            entry["files"] = _paths(entry["files"])
        if isinstance(entry.get("code_symbols"), list):
            entry["code_symbols"] = _symbols(entry["code_symbols"])
        for key in ("add", "remove"):
            if isinstance(entry.get(key), dict):
                entry[key] = _list_edits(entry[key])
        if isinstance(entry.get("links"), list):
            entry["links"] = _links(entry["links"])
        checked = entry.pop("checked", False)
        if checked or _touches_code(entry, entry.get("add"), entry.get("remove")):
            entry["written_commit"] = head
        prepared.append(entry)
    prepared_workflows = []
    for entry in workflows:
        entry = dict(entry)
        entry.pop("checked", None)  # workflows have no code to check
        if isinstance(entry.get("links"), list):
            entry["links"] = _links(entry["links"])
        for key in ("add", "remove"):
            if isinstance(entry.get(key), dict):
                entry[key] = _list_edits(entry[key])
        prepared_workflows.append(entry)
    workflows = prepared_workflows

    db = get_db()
    try:
        result = db.index_entries(prepared, workflows)

        warnings = []
        for kind, entries, field in (("feature", prepared, "uses"), ("workflow", workflows, "depends_on")):
            for entry in entries:
                refs = list(entry.get(field) or []) + list((entry.get("add") or {}).get(field) or [])
                for ref in refs:
                    if not db.get_feature(ref):
                        warnings.append(f"{entry.get('id')}: {field} references unknown feature {ref}")

        written = set(result["created"]) | set(result["updated"])
        if written:
            regenerate_markdown()
            _ensure_embed_worker()
            for entry in prepared:
                if entry.get("id") in written:
                    embeddings.queue_embed_feature(db, entry["id"])
            for entry in workflows:
                if entry.get("id") in written:
                    embeddings.queue_embed_workflow(db, entry["id"])

        out = {"ok": not result["errors"], "created": result["created"], "updated": result["updated"]}
        if result["errors"]:
            out["errors"] = result["errors"]
        if warnings:
            out["warnings"] = warnings
        return json.dumps(out, ensure_ascii=False)
    finally:
        db.close()


@mcp.tool(name="map")
def show_map() -> str:
    """Rewrite the visual map, .feat-tree/map.html, and return its path.

    When: the user wants to see the map. Open the file in a browser, for example with `open <path>` on macOS.
    Journeys are drawn as lines through their features, with built, planned and possibly stale features marked."""
    if not tree_exists():
        return NO_TREE
    db = get_db()
    try:
        path = write_map(db)
        counts = db.count_entries()
        return json.dumps({"ok": True, "path": str(path), "features": counts["features"],
                           "workflows": counts["workflows"]})
    finally:
        db.close()


@mcp.tool()
def lanes() -> str:
    """Which features each lane (git worktree) is changing, read from git; nothing needs to be recorded.

    When: before planning or starting work that might overlap another lane, and to see who is working on what.
    Shows tracks (branches other lanes were created from), lanes in progress with their latest commit,
    features changed in more than one lane, parked lanes and lanes without changes."""
    db = get_db() if tree_exists() else None
    try:
        return lane_reader.board(_lanes(db), time.time())
    finally:
        if db:
            db.close()


def main():
    mcp.run()


if __name__ == "__main__":
    main()
