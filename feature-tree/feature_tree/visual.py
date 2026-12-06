# feature_tree/visual.py
"""The visual map: one self-contained HTML file showing the feature tree.

Every feature is a dot on one sheet, grouped by the first part of its ID, so the
whole project fits on one screen; a reader beside it shows any entry, journey or
lane, and selecting one marks on the sheet what it uses, what uses it, a
journey's route, a lane's changes or the stale entries.
"""
from __future__ import annotations

import html
import json
import time
from datetime import datetime


def _load(value) -> list:
    return json.loads(value) if value else []


PICTURE_TYPES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")


def _links(raw, link_path) -> list[dict]:
    """Links with a file URL when the target exists, so the page can open or show them."""
    out = []
    for link in _load(raw):
        link = {"path": link} if isinstance(link, str) else dict(link)
        path = link.get("path", "")
        if "://" in path:
            link["url"] = path
        else:
            found = link_path(path) if link_path else None
            if found and found.is_dir() and (found / "index.html").is_file():
                found = found / "index.html"
            link["url"] = found.resolve().as_uri() if found else None
        link["picture"] = path.lower().endswith(PICTURE_TYPES)
        out.append(link)
    return out


def _lane_data(found: list, now: float) -> tuple[list[dict], dict]:
    """Lanes as plain data, with their state, and features changed in more than one lane."""
    if not found:
        return [], {}
    from feature_tree import lanes as lane_reader
    in_progress, parked, _ = lane_reader.sort_out(found, now)
    bases = {l.base for l in found}
    out = []
    for lane in found:
        if lane.branch in bases and lane.active:
            state = "track"
        elif lane in in_progress:
            state = "in progress"
        elif lane in parked:
            state = "parked"
        else:
            state = "no changes"
        out.append({
            "branch": lane.branch, "base": lane.base, "commits": lane.commits,
            "lastActive": lane.last_active, "subject": lane.last_subject,
            "features": lane.features, "unmapped": len(lane.unmapped), "state": state,
            "children": sum(1 for l in found if l.base == lane.branch),
        })
    clashes = lane_reader.collisions([l for l in in_progress if l.branch not in bases])
    return out, clashes


def map_data(db, checker, project_name: str, link_path=None, lanes=None) -> dict:
    """Everything the page needs, as plain data.

    link_path finds a linked file on disk; lanes are the git worktrees read by lanes.py.
    """
    features = [dict(r) for r in db.conn.execute("SELECT * FROM features ORDER BY id")]
    workflows = [dict(r) for r in db.conn.execute("SELECT * FROM workflows ORDER BY id")]

    used_by: dict[str, list[str]] = {}
    for f in features:
        for ref in _load(f.get("uses")):
            used_by.setdefault(ref, []).append(f["id"])
    journeys_of: dict[str, list[str]] = {}
    for w in workflows:
        if w.get("status") == "archived":
            continue
        for ref in _load(w.get("depends_on")):
            journeys_of.setdefault(ref, []).append(w["id"])

    out_features = []
    for f in features:
        symbols = [s if isinstance(s, dict) else {"name": str(s)} for s in _load(f.get("code_symbols"))]
        unfinished = f.get("being_modified")
        out_features.append({
            "id": f["id"],
            "name": f["name"],
            "status": f.get("status") or "planned",
            "description": f.get("description") or "",
            "notes": f.get("technical_notes") or "",
            "files": _load(f.get("files")),
            "symbols": symbols,
            "uses": _load(f.get("uses")),
            "usedBy": sorted(used_by.get(f["id"], [])),
            "journeys": journeys_of.get(f["id"], []),
            "confidence": f.get("confidence"),
            "unfinished": unfinished if unfinished not in (None, "", "none") else None,
            "message": f.get("important_message") or "",
            "links": _links(f.get("links"), link_path),
            "stale": [],
            "elsewhere": [],
        })
        if f.get("status") != "archived":
            out_features[-1]["stale"], out_features[-1]["elsewhere"] = checker.check(f)

    out_journeys = [{
        "id": w["id"],
        "name": w["name"],
        "status": w.get("status") or "planned",
        "description": w.get("description") or "",
        "purpose": w.get("purpose") or "",
        "steps": _load(w.get("steps")),
        "features": _load(w.get("depends_on")),
        "links": _links(w.get("links"), link_path),
    } for w in workflows]

    lane_list, clashes = _lane_data(lanes or [], time.time())
    return {
        "project": project_name,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "features": out_features,
        "journeys": out_journeys,
        "lanes": lane_list,
        "clashes": clashes,
    }


def render_map(data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    return (TEMPLATE
            .replace("__TITLE__", html.escape(data["project"]))
            .replace("__DATA__", payload))


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__ feature tree</title>
<style>
:root {
  color-scheme: light dark;
  --side: #EFEFEC;
  --ground: #F8F8F6;
  --card: #FFFFFF;
  --ink: rgba(0, 0, 0, 0.86);
  --ink-2: rgba(0, 0, 0, 0.54);
  --ink-3: rgba(0, 0, 0, 0.32);
  --hair: rgba(0, 0, 0, 0.08);
  --fill: rgba(0, 0, 0, 0.05);
  --fill-2: rgba(0, 0, 0, 0.08);
  --dot: #57585E;
  --dot-away: rgba(87, 88, 94, 0.36);
  --tag: #1D1D1F;
  --tag-ink: #FFFFFF;
  --blue: #0A72E8;
  --purple: #9A4FD6;
  --orange: #E07800;
  --orange-ink: #B35F00;
  --green: #1F9D55;
  --red: #E0352B;
  --grain-opacity: 0.045;
  --font: system-ui, -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif;
  --mono: ui-monospace, "SF Mono", Menlo, monospace;
  --ease: cubic-bezier(0.2, 0.8, 0.2, 1);
}
@media (prefers-color-scheme: dark) {
  :root:not(.light) {
    --side: #252527; --ground: #1C1C1E; --card: #2A2A2D;
    --ink: rgba(255, 255, 255, 0.88); --ink-2: rgba(255, 255, 255, 0.56); --ink-3: rgba(255, 255, 255, 0.30);
    --hair: rgba(255, 255, 255, 0.09); --fill: rgba(255, 255, 255, 0.06); --fill-2: rgba(255, 255, 255, 0.10);
    --dot: #C9C9CF; --dot-away: rgba(201, 201, 207, 0.34); --tag: #F2F2F4; --tag-ink: #1C1C1E;
    --blue: #3D9BFF; --purple: #C08AF5; --orange: #FF9A2E; --orange-ink: #FFA94D; --green: #38C172; --red: #FF5A4F;
    --grain-opacity: 0.06;
  }
}
:root.dark {
  --side: #252527; --ground: #1C1C1E; --card: #2A2A2D;
  --ink: rgba(255, 255, 255, 0.88); --ink-2: rgba(255, 255, 255, 0.56); --ink-3: rgba(255, 255, 255, 0.30);
  --hair: rgba(255, 255, 255, 0.09); --fill: rgba(255, 255, 255, 0.06); --fill-2: rgba(255, 255, 255, 0.10);
  --dot: #C9C9CF; --dot-away: rgba(201, 201, 207, 0.34); --tag: #F2F2F4; --tag-ink: #1C1C1E;
  --blue: #3D9BFF; --purple: #C08AF5; --orange: #FF9A2E; --orange-ink: #FFA94D; --green: #38C172; --red: #FF5A4F;
  --grain-opacity: 0.06;
}
* { box-sizing: border-box; }
html, body { margin: 0; height: 100%; }
body {
  font: 13px/1.45 var(--font); color: var(--ink); background: var(--ground);
  -webkit-font-smoothing: antialiased; overflow: hidden;
}
button { font: inherit; color: inherit; background: none; border: 0; padding: 0; cursor: pointer; text-align: left; }
:focus-visible { outline: 2px solid var(--blue); outline-offset: 1px; border-radius: 4px; }
.app { display: grid; grid-template-columns: 268px minmax(0, 1fr) 392px; height: 100vh; }

/* Sidebar */
.side { background: var(--side); border-right: 1px solid var(--hair); display: flex; flex-direction: column; min-height: 0; }
.side header { padding: 22px 20px 14px; }
.side h1 { margin: 0; font-size: 17px; font-weight: 600; letter-spacing: -0.01em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.side header p { margin: 2px 0 0; font-size: 11px; color: var(--ink-3); }
.search { margin: 0 14px 10px; position: relative; }
.search input {
  width: 100%; height: 28px; border-radius: 7px; border: 0; background: var(--fill-2);
  padding: 0 28px 0 28px; font: inherit; color: var(--ink); outline: none;
}
.search input:focus { box-shadow: 0 0 0 3px color-mix(in srgb, var(--blue) 35%, transparent); background: var(--card); }
.search input::placeholder { color: var(--ink-3); }
.search svg { position: absolute; left: 9px; top: 8px; width: 12px; height: 12px; stroke: var(--ink-3); fill: none; stroke-width: 1.6; }
.search kbd {
  position: absolute; right: 7px; top: 6px; font: 10.5px/16px var(--font); color: var(--ink-3);
  border: 1px solid var(--hair); border-radius: 4px; padding: 0 5px;
}
.search input:focus ~ kbd, .search input:not(:placeholder-shown) ~ kbd { display: none; }
.nav { overflow-y: auto; padding: 0 10px 24px; flex: 1; min-height: 0; }
.nav h2 {
  margin: 18px 10px 4px; font-size: 11px; font-weight: 600; color: var(--ink-3);
  display: flex; justify-content: space-between;
}
.row {
  display: flex; align-items: center; gap: 9px; width: 100%; min-height: 26px; padding: 3px 10px;
  border-radius: 6px; color: var(--ink);
}
.row:hover { background: var(--fill); }
.row.on { background: var(--fill-2); }
.row .t { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.row .n { font-size: 11px; color: var(--ink-3); font-variant-numeric: tabular-nums; flex: none; }
.row .n.red { color: var(--red); }
.row.two { align-items: flex-start; padding-top: 5px; padding-bottom: 5px; }
.row.two .sym { margin-top: 5px; }
.row .sub { display: block; font-size: 11px; color: var(--ink-2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.row.quiet { color: var(--ink-2); }
.row.wrap { align-items: flex-start; padding-top: 4px; padding-bottom: 4px; }
.row.wrap .t { white-space: normal; line-height: 17px; }
.row.wrap .sym { margin-top: 7px; }
.row.wrap .n { margin-top: 1px; }
.nav .note { margin: 4px 10px 0; font-size: 11px; color: var(--ink-3); }
.sym { flex: none; width: 8px; height: 8px; border-radius: 50%; background: var(--dot); }
.sym.ring { background: none; border: 1.5px solid var(--dot); }
.sym.orange { background: var(--orange); }
.sym.green { background: var(--green); }
.sym.grey { background: var(--ink-3); }
.sym.away { background: var(--dot-away); }
.sym.line { width: 12px; height: 3px; border-radius: 2px; background: var(--blue); opacity: 0.8; }
.sym.line.planned { background: repeating-linear-gradient(90deg, var(--blue) 0 3px, transparent 3px 5px); }
.sym.all { background: none; width: 9px; height: 9px; border-radius: 2px;
  background-image: radial-gradient(circle, var(--dot) 1.3px, transparent 1.6px); background-size: 4.5px 4.5px; }
.results .row { min-height: 0; padding: 5px 10px; align-items: flex-start; }
.results .row .sym { margin-top: 5px; }
.results .row .t { white-space: normal; }
.results .row.active { background: var(--blue); color: #fff; }
.results .row.active .sub, .results .row.active .sym { color: rgba(255,255,255,0.8); }
.results .row.active .sym { background: #fff; }
.results .row.active .sym.ring { background: none; border-color: #fff; }
.results mark { background: none; color: inherit; font-weight: 600; }
.results .none { padding: 8px 10px; color: var(--ink-2); }

/* Field */
.app { position: relative; }
.side, .reader { position: relative; z-index: 1; }
.field { position: relative; overflow: auto; min-width: 0; }
.app::before {
  content: ""; position: absolute; inset: 0; pointer-events: none; opacity: var(--grain-opacity); z-index: 0;
  background-image: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='160' height='160'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='3' stitchTiles='stitch'/><feColorMatrix values='0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 1.4 0'/></filter><rect width='100%' height='100%' filter='url(%23n)'/></svg>");
}
.sheet { position: relative; z-index: 2; padding: 28px 36px 40px; column-gap: 30px; }
.cat { break-inside: avoid; padding: 0 0 19px; }
.cat h3 { margin: 0 0 7px; font-size: 12px; font-weight: 600; line-height: 16px; }
.cat h3 button { display: inline-flex; gap: 6px; align-items: baseline; color: var(--ink); max-width: 100%; }
.cat h3 button .t { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cat h3 button:hover .t { text-decoration: underline; text-decoration-color: var(--ink-3); text-underline-offset: 2px; }
.cat h3 .n { font-weight: 400; color: var(--ink-3); font-size: 11px; font-variant-numeric: tabular-nums; }
.dots { display: flex; flex-wrap: wrap; margin-left: -3px; }
.d { width: 14px; height: 14px; position: relative; flex: none; }
.d::after {
  content: ""; position: absolute; left: 3px; top: 3px; width: 8px; height: 8px; border-radius: 50%;
  background: var(--dot);
}
.d.planned::after { background: none; box-shadow: inset 0 0 0 1.5px var(--dot); }
.d.away::after { background: var(--dot-away); }
.d.archived { display: none; }
.show-archived .d.archived { display: block; }
.d.archived::after { background: none; box-shadow: inset 0 0 0 1px var(--ink-3); }
.d:hover::after { transform: scale(1.35); }

.named .dots { display: block; margin: 0; }
.named .d { width: 100%; height: auto; display: flex; align-items: flex-start; gap: 9px; padding: 4px 0; }
.named .d::after { position: static; flex: none; margin-top: 5px; order: -1; }
.named .d .t b { font-weight: 400; display: block; }
.named .d .t small { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; font-size: 11.5px; line-height: 16px; color: var(--ink-2); margin-top: 1px; }
.named .d { padding: 5px 0 7px; }
.named .d .t { font-size: 13px; line-height: 18px; color: var(--ink); }
.named .d:hover .t b { text-decoration: underline; text-decoration-color: var(--ink-3); text-underline-offset: 2px; }
.named .d:hover::after { transform: none; }
.named .cat { padding-bottom: 26px; }
.named .cat h3 { margin-bottom: 4px; color: var(--ink-2); }

.ready .d::after { transition: opacity 220ms ease, background-color 220ms ease, box-shadow 220ms ease, transform 160ms var(--ease); }
.ready .d .t { transition: opacity 220ms ease; }
.mode .d:not(.on)::after { opacity: 0.16; }
.mode .d:not(.on) .t { opacity: 0.35; }
.mode .cat h3 { transition: opacity 220ms ease; }
.mode .cat:not(.hit) h3 { opacity: 0.4; }
.d.on.self::after { background: var(--blue); box-shadow: none; }
.d.on.uses::after { background: var(--blue); box-shadow: none; }
.d.on.usedby::after { background: var(--purple); box-shadow: none; }
.d.on.planned.uses::after, .d.on.planned.usedby::after { background: none; }
.d.on.planned.uses::after { box-shadow: inset 0 0 0 1.5px var(--blue); }
.d.on.planned.usedby::after { box-shadow: inset 0 0 0 1.5px var(--purple); }
.d.on.stop::after { background: var(--blue); }
.d.on.stop.first::after { box-shadow: 0 0 0 3px color-mix(in srgb, var(--blue) 28%, transparent); }
.d.on.stop.planned::after { background: var(--card); box-shadow: inset 0 0 0 2px var(--blue); }
.d.on.stale::after { background: var(--orange); box-shadow: none; }
.d.on.lane::after { background: var(--green); }
.d.on.lane.planned::after { background: none; box-shadow: inset 0 0 0 1.5px var(--green); }
.d.on.clash::after { background: var(--red); box-shadow: none; }
.d.on.found::after { background: var(--ink); }
.d.on.found.planned::after { background: none; box-shadow: inset 0 0 0 1.5px var(--ink); }

.overlay { position: absolute; left: 0; top: 0; pointer-events: none; overflow: visible; z-index: 1; }
.overlay path { fill: none; stroke-linecap: round; stroke-linejoin: round; }
.overlay .rel { stroke-width: 1; opacity: 0.5; }
.overlay .rel.uses { stroke: var(--blue); }
.overlay .rel.usedby { stroke: var(--purple); }
.overlay .route { stroke: var(--blue); stroke-width: 1.6; opacity: 0.75; }
.overlay .num {
  font: 600 9px/1 var(--font); fill: var(--blue); letter-spacing: -0.02em; font-variant-numeric: tabular-nums;
  paint-order: stroke; stroke: var(--ground); stroke-width: 3px; stroke-linejoin: round;
}
.ready .overlay .num { animation: num-in 240ms ease both; }
@keyframes num-in { from { opacity: 0; } }
.selring {
  position: absolute; left: 0; top: 0; width: 18px; height: 18px; margin: -9px 0 0 -9px; border-radius: 50%;
  box-shadow: 0 0 0 2px var(--blue); pointer-events: none; z-index: 3; opacity: 0;
}
.ready .selring { transition: transform 380ms var(--ease), opacity 200ms ease; }
.selring.show { opacity: 1; }
.tag {
  position: absolute; left: 0; top: 0; z-index: 4; pointer-events: none; white-space: nowrap;
  background: var(--tag); color: var(--tag-ink); font-size: 11.5px; line-height: 16px; font-weight: 500;
  padding: 3px 8px; border-radius: 6px; transform: translate(-50%, calc(-100% - 10px)); opacity: 0;
  max-width: 320px; overflow: hidden; text-overflow: ellipsis;
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.14);
}
.tag.show { opacity: 1; transition: opacity 120ms ease; }
.tag .k { opacity: 0.6; font-weight: 400; margin-left: 6px; }

/* Reader */
.reader { background: var(--card); border-left: 1px solid var(--hair); overflow-y: auto; min-height: 0; }
.page { padding: 22px 28px 48px; }
.ready .page.enter { animation: enter 240ms var(--ease); }
.ready .page.enter.back { animation-name: enter-back; }
.ready .page.peek { animation: none; }
@keyframes enter { from { opacity: 0; transform: translateX(10px); } }
@keyframes enter-back { from { opacity: 0; transform: translateX(-10px); } }
.bar { display: flex; align-items: center; justify-content: space-between; min-height: 22px; margin: 0 0 12px; gap: 8px; }
.bar button { color: var(--ink-2); font-size: 12px; display: inline-flex; align-items: center; gap: 4px; padding: 2px 6px 2px 2px; border-radius: 5px; max-width: 260px; }
.bar button span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.bar button:hover { background: var(--fill); color: var(--ink); }
.bar .x { padding: 2px 6px; font-size: 15px; line-height: 1; }
.eyebrow { margin: 0; font-size: 11px; color: var(--ink-3); display: flex; gap: 6px; align-items: baseline; flex-wrap: wrap; }
.eyebrow code { font: 11px var(--mono); color: var(--ink-3); }
.page h2 { margin: 4px 0 8px; font-size: 20px; line-height: 1.25; font-weight: 600; letter-spacing: -0.012em; }
.state { display: flex; flex-wrap: wrap; gap: 6px; margin: 0 0 14px; }
.pill { display: inline-flex; align-items: center; gap: 6px; font-size: 11.5px; padding: 2px 8px 2px 7px; border-radius: 999px; background: var(--fill); color: var(--ink-2); }
.pill.orange { color: var(--orange-ink); background: color-mix(in srgb, var(--orange) 12%, transparent); }
.pill.green { color: var(--green); background: color-mix(in srgb, var(--green) 12%, transparent); }
.pill.red { color: var(--red); background: color-mix(in srgb, var(--red) 11%, transparent); }
.pill .sym { width: 7px; height: 7px; }
.pill .sym.line { width: 12px; height: 3px; }
.lede { margin: 0 0 14px; font-size: 13.5px; line-height: 1.55; }
.quiet { color: var(--ink-2); }
.callout { margin: 0 0 14px; padding: 8px 12px; border-radius: 8px; font-size: 12px; line-height: 1.5; background: var(--fill); }
.callout.orange { background: color-mix(in srgb, var(--orange) 10%, transparent); color: var(--orange-ink); }
.page h4 {
  margin: 22px 0 6px; font-size: 11px; font-weight: 600; color: var(--ink-3);
  display: flex; align-items: center; gap: 7px;
}
.page h4 .k { width: 10px; height: 2px; border-radius: 1px; }
.page h4 .k.uses { background: var(--blue); }
.page h4 .k.usedby { background: var(--purple); }
.notes { font-size: 12px; line-height: 1.55; color: var(--ink-2); margin: 0; white-space: pre-line; }
.notes.clamp { display: -webkit-box; -webkit-line-clamp: 5; -webkit-box-orient: vertical; overflow: hidden; }
.more { color: var(--blue); font-size: 12px; margin-top: 4px; }
.list { margin: 0 -8px; }
.item { display: flex; align-items: flex-start; gap: 9px; width: 100%; padding: 4px 8px; border-radius: 6px; }
.item:hover { background: var(--fill); }
.item .sym { margin-top: 5px; }
.item .t { flex: 1; min-width: 0; }
.item .t b { font-weight: 400; display: block; }
.item .t small { display: block; font-size: 11px; color: var(--ink-3); }
.item .t small.orange { color: var(--orange-ink); }
.item .num { flex: none; width: 16px; font-size: 11px; color: var(--ink-3); text-align: right; margin-top: 1px; font-variant-numeric: tabular-nums; }
.subhead { margin: 12px 0 2px; font-size: 11px; color: var(--ink-2); font-weight: 500; }
.code { margin: 0; padding: 0; list-style: none; font: 11.5px/1.6 var(--mono); color: var(--ink-2); }
.code li { overflow-wrap: anywhere; }
.code .w { color: var(--ink-3); }
ol.steps { margin: 0; padding-left: 18px; font-size: 12.5px; line-height: 1.55; color: var(--ink-2); }
ol.steps li { margin: 0 0 4px; padding-left: 2px; }
.links a { color: var(--blue); text-decoration: none; }
.links a:hover { text-decoration: underline; }
.links p { margin: 0 0 10px; font-size: 12px; }
.links .k { color: var(--ink-3); display: block; font-size: 11px; }
.links img { display: block; max-width: 100%; max-height: 220px; margin: 4px 0; border-radius: 8px; border: 1px solid var(--hair); }
.big { font-size: 26px; font-weight: 600; letter-spacing: -0.02em; margin: 2px 0 6px; line-height: 1.15; }
.facts { margin: 18px -8px 0; }
.legend { display: flex; gap: 18px; margin-top: 26px; font-size: 11.5px; color: var(--ink-2); }
.legend span { display: inline-flex; align-items: center; gap: 7px; }
.hint { margin-top: 10px; font-size: 11.5px; color: var(--ink-3); line-height: 1.5; }
.empty-note { color: var(--ink-2); font-size: 13px; line-height: 1.55; }

@media (prefers-reduced-motion: reduce) {
  .ready .selring, .ready .d::after { transition: none !important; }
  .ready .page.enter { animation: none !important; }
}
@media (max-width: 1360px) {
  .app { grid-template-columns: 224px minmax(0, 1fr) 304px; }
  .page { padding: 20px 22px 40px; }
  .sheet { padding: 22px 28px 32px; column-gap: 24px; }
  .cat { padding-bottom: 15px; }
  .cat h3 { margin-bottom: 5px; }
  .d { width: 12px; height: 12px; }
  .d::after { left: 2px; top: 2px; }
}
@media (max-width: 1100px) { .app { grid-template-columns: 204px minmax(0, 1fr) 288px; } }
</style>
</head>
<body>
<div class="app" id="app">
  <aside class="side">
    <header><h1 id="title"></h1><p id="updated"></p></header>
    <div class="search">
      <svg viewBox="0 0 12 12" aria-hidden="true"><circle cx="5" cy="5" r="3.9"/><path d="M8 8l3 3"/></svg>
      <input id="q" type="search" placeholder="Find an entry" aria-label="Find an entry" autocomplete="off" spellcheck="false">
      <kbd>/</kbd>
    </div>
    <div class="nav" id="nav"></div>
  </aside>
  <main class="field" id="field">
    <div class="sheet" id="sheet"></div>
    <svg class="overlay" id="overlay"></svg>
    <div class="selring" id="ring"></div>
    <div class="tag" id="tag"></div>
  </main>
  <aside class="reader" id="reader" aria-live="polite"></aside>
</div>
<script type="application/json" id="data">__DATA__</script>
<script>
(function () {
  const D = JSON.parse(document.getElementById("data").textContent);
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const plural = (n, w, ws) => `${n} ${n === 1 ? w : (ws || w + "s")}`;
  const ago = t => {
    if (!t) return "no activity";
    const s = Date.now() / 1000 - t;
    if (s < 90) return "just now";
    if (s < 3600) return `${Math.floor(s / 60)} min ago`;
    if (s < 48 * 3600) return `${Math.floor(s / 3600)} h ago`;
    return `${Math.floor(s / 86400)} days ago`;
  };

  const features = D.features;
  const byId = new Map(features.map(f => [f.id, f]));
  const journeys = D.journeys.slice().sort((a, b) => a.name.localeCompare(b.name));
  const jById = new Map(journeys.map(j => [j.id, j]));
  const lanes = D.lanes || [];
  const clashes = D.clashes || {};
  const laneBy = new Map(lanes.map(l => [l.branch, l]));
  const live = features.filter(f => f.status !== "archived");
  const changingIn = new Map();
  for (const l of lanes) if (l.state === "in progress") for (const id of l.features) {
    if (!changingIn.has(id)) changingIn.set(id, []);
    changingIn.get(id).push(l.branch);
  }

  const humanize = k => k.charAt(0) + k.slice(1).toLowerCase().replace(/_/g, " ");
  const cats = new Map();
  for (const f of features) {
    const key = f.id.split(".")[0];
    if (!cats.has(key)) cats.set(key, { key, root: null, feats: [] });
    if (f.id === key) cats.get(key).root = f; else cats.get(key).feats.push(f);
  }
  const rank = f => f.status === "active" ? 0 : f.status === "planned" ? 1 : 2;
  for (const c of cats.values()) {
    c.title = c.root ? c.root.name : humanize(c.key);
    if (!c.feats.length && c.root) { c.feats.push(c.root); c.single = true; }
    c.feats.sort((a, b) => rank(a) - rank(b));
  }
  const catList = [...cats.values()].sort((a, b) => a.title.localeCompare(b.title));
  const catOf = id => cats.get(String(id).split(".")[0]);
  const isCategoryRoot = id => { const c = catOf(id); return c && c.root && c.root.id === id && !c.single; };
  const entries = live.filter(f => !isCategoryRoot(f.id));
  const named = entries.length <= 60;

  const isAway = f => f.status === "active" && f.elsewhere.length > 0;
  const branchesOf = f => {
    const m = /\(([^)]*)\)/.exec(f.elsewhere[0] || "");
    return m ? m[1] : "other branches";
  };
  const counts = {
    planned: entries.filter(f => f.status === "planned").length,
    stale: entries.filter(f => f.stale.length).length,
    away: entries.filter(isAway).length,
    archived: features.length - live.length + D.journeys.filter(j => j.status === "archived").length,
  };
  const plannedIn = j => j.features.filter(id => byId.get(id) && byId.get(id).status === "planned").length;
  const archivedIn = j => j.features.filter(id => byId.get(id) && byId.get(id).status === "archived").length;
  const dotClass = f => `d ${f.status}${isAway(f) ? " away" : ""}`;
  const laneClashes = l => l.features.filter(id => clashes[id] && clashes[id].includes(l.branch));

  /* State: sel is an entry, focus is a way of looking at the whole field. */
  const S = { sel: "", focus: "", q: "" };
  const hash = new URLSearchParams(location.hash.slice(1));
  for (const k of ["sel", "focus", "q"]) if (hash.get(k)) S[k] = hash.get(k);
  if (hash.get("theme")) document.documentElement.classList.add(hash.get("theme"));
  let trail = [];
  let hover = "";
  let active = 0;
  let lastPage = "";

  function save() {
    const p = new URLSearchParams();
    if (S.sel) p.set("sel", S.sel);
    if (S.focus) p.set("focus", S.focus);
    if (S.q) p.set("q", S.q);
    if (hash.get("theme")) p.set("theme", hash.get("theme"));
    history.replaceState(null, "", p.toString() ? "#" + p.toString() : location.pathname);
  }

  /* Sidebar */
  function symFor(f) {
    return `<i class="sym${f.status === "planned" ? " ring" : ""}${f.status === "archived" ? " grey" : ""}${isAway(f) ? " away" : ""}"></i>`;
  }
  function navRow(focus, sym, text, n, extra = "", title = "") {
    return `<button type="button" class="row${S.focus === focus && !S.q ? " on" : ""} ${extra}" data-focus="${esc(focus)}"${title ? ` title="${esc(title)}"` : ""}>${sym}<span class="t">${text}</span>${n}</button>`;
  }
  let navWasSearch = false;
  function renderNav() {
    if (S.q) { navWasSearch = true; return renderResults(); }
    if (navWasSearch) { navWasSearch = false; requestAnimationFrame(() => { $("nav").scrollTop = 0; }); }
    let h = navRow("", `<i class="sym all"></i>`, "All features", `<span class="n">${entries.length}</span>`);
    if (counts.planned) h += navRow("planned", `<i class="sym ring"></i>`, "Planned", `<span class="n">${counts.planned}</span>`);
    if (counts.away) h += navRow("away", `<i class="sym away"></i>`, "On other branches", `<span class="n">${counts.away}</span>`);
    if (counts.stale) h += navRow("stale", `<i class="sym orange"></i>`, "May be stale", `<span class="n">${counts.stale}</span>`);
    if (counts.archived) h += navRow("archived", `<i class="sym grey"></i>`, "Archived", `<span class="n">${counts.archived}</span>`);
    if (lanes.length) {
      const order = { "in progress": 0, track: 1, parked: 2 };
      const shown = lanes.filter(l => l.state in order).sort((a, b) => order[a.state] - order[b.state] || b.lastActive - a.lastActive);
      const idle = lanes.filter(l => !(l.state in order));
      h += `<h2><span>Lanes</span><span>${shown.length}</span></h2>`;
      h += shown.map(l => {
        const c = laneClashes(l).length;
        if (l.state === "parked") {
          return navRow("l:" + l.branch, `<i class="sym grey"></i>`, esc(l.branch), `<span class="n">parked</span>`, "quiet");
        }
        const sub = l.state === "track"
          ? `track, ${plural(l.features.length, "feature")} since ${esc(l.base)}`
          : `${plural(l.features.length, "feature")}, ${c ? `<span style="color:var(--red)">${c} shared</span>` : ago(l.lastActive)}`;
        return navRow("l:" + l.branch, `<i class="sym ${l.state === "track" ? "ring" : "green"}"></i>`,
          `${esc(l.branch)}<span class="sub">${sub}</span>`, "", "two");
      }).join("");
      if (idle.length) h += `<p class="note">${plural(idle.length, "lane")} without changes</p>`;
    }
    const js = journeys.filter(j => j.status !== "archived");
    if (js.length) {
      h += `<h2><span>Journeys</span><span>${js.length}</span></h2>`;
      h += js.map(j => {
        const p = plannedIn(j);
        return navRow("j:" + j.id, `<i class="sym line${j.status === "planned" || p ? " planned" : ""}"></i>`, esc(j.name),
          p ? `<span class="n">${p} to build</span>` : "", "wrap");
      }).join("");
    }
    return h;
  }

  /* Search */
  let results = [];
  function search(q) {
    const s = q.toLowerCase();
    const out = [];
    const scoreOf = (nameRaw, idRaw, text, deep) => {
      const name = nameRaw.toLowerCase(), id = idRaw.toLowerCase();
      if (name === s) return 120;
      if (name.startsWith(s)) return 100;
      if (name.includes(" " + s)) return 80;
      if (name.includes(s)) return 60;
      if (id.includes(s)) return 50;
      if (text.toLowerCase().includes(s)) return 20;
      return deep() ? 10 : 0;
    };
    for (const f of features) {
      if (f.status === "archived" && S.focus !== "archived") continue;
      const score = scoreOf(f.name, f.id, f.description, () =>
        f.files.some(p => p.toLowerCase().includes(s)) || f.symbols.some(x => String(x.name).toLowerCase().includes(s)));
      if (score) out.push([score, { kind: "f", id: f.id, name: f.name, f }]);
    }
    for (const j of journeys) {
      if (j.status === "archived" && S.focus !== "archived") continue;
      const score = scoreOf(j.name, j.id, j.description + " " + j.purpose, () => j.steps.some(x => String(x).toLowerCase().includes(s)));
      if (score) out.push([score, { kind: "j", id: j.id, name: j.name, j }]);
    }
    out.sort((a, b) => b[0] - a[0] || a[1].name.length - b[1].name.length);
    return out.map(x => x[1]);
  }
  const activeHit = () => results[active] || null;
  const activeFeature = () => { const h = activeHit(); return h && h.kind === "f" ? h.f : null; };
  function mark(text, q) {
    const i = text.toLowerCase().indexOf(q.toLowerCase());
    if (i < 0) return esc(text);
    return esc(text.slice(0, i)) + "<mark>" + esc(text.slice(i, i + q.length)) + "</mark>" + esc(text.slice(i + q.length));
  }
  function renderResults() {
    results = search(S.q);
    active = Math.min(active, Math.max(0, results.length - 1));
    if (!results.length) return `<div class="results"><p class="none">Nothing matches “${esc(S.q)}”.</p></div>`;
    const shown = results.slice(0, 60);
    return `<div class="results"><h2 style="margin:6px 10px 4px;font-size:11px;font-weight:600;color:var(--ink-3)">${plural(results.length, "match", "matches")}</h2>` +
      shown.map((h, i) => h.kind === "j"
        ? `<button type="button" class="row${i === active ? " active" : ""}" data-focus="j:${esc(h.id)}" data-i="${i}"><i class="sym line${plannedIn(h.j) ? " planned" : ""}"></i>
        <span class="t">${mark(h.name, S.q)}<span class="sub">Journey through ${plural(h.j.features.length, "feature")}</span></span></button>`
        : `<button type="button" class="row${i === active ? " active" : ""}" data-f="${esc(h.id)}" data-i="${i}">${symFor(h.f)}
        <span class="t">${mark(h.name, S.q)}<span class="sub">${esc(catOf(h.id).title)}</span></span></button>`).join("") + `</div>`;
  }

  /* Field */
  function renderSheet() {
    const sheet = $("sheet");
    sheet.classList.toggle("named", named);
    sheet.innerHTML = catList.map(c => {
      const n = c.feats.filter(f => f.status !== "archived").length;
      const dots = c.feats.map(f => `<button type="button" class="${esc(dotClass(f))}" data-f="${esc(f.id)}" aria-label="${esc(f.name)}">${named ? `<span class="t"><b>${esc(f.name)}</b>${f.description ? `<small>${esc(f.description)}</small>` : ""}</span>` : ""}</button>`).join("");
      return `<section class="cat" data-cat="${esc(c.key)}"><h3><button type="button" data-cat="${esc(c.key)}"><span class="t">${esc(c.title)}</span><span class="n">${n}</span></button></h3><div class="dots">${dots}</div></section>`;
    }).join("");
    layout();
  }
  function layout() {
    const sheet = $("sheet");
    const w = $("field").clientWidth - 72;
    const minCol = named ? 260 : 168;
    const cols = Math.max(1, Math.min(catList.length, Math.floor((w + 30) / (minCol + 30))));
    sheet.style.columnCount = cols;
    if (named) sheet.style.maxWidth = (cols * 320 + 72) + "px";
  }

  function centerOf(id) {
    const el = $("sheet").querySelector(`.d[data-f="${CSS.escape(id)}"]`);
    if (!el || !el.offsetParent) return null;
    const r = el.getBoundingClientRect(), fr = $("field").getBoundingClientRect();
    const field = $("field");
    if (named) {
      return { x: r.left - fr.left + field.scrollLeft + 7, y: r.top - fr.top + field.scrollTop + 13, el };
    }
    return { x: r.left - fr.left + field.scrollLeft + r.width / 2, y: r.top - fr.top + field.scrollTop + r.height / 2, el };
  }

  function modeOf() {
    if (S.sel && byId.has(S.sel) && !isCategoryRoot(S.sel)) return "sel";
    if (S.q) return "search";
    if (S.sel && isCategoryRoot(S.sel)) return "cat";
    if (S.focus) return S.focus.split(":")[0];
    return "";
  }

  function paintField() {
    const sheet = $("sheet");
    const mode = modeOf();
    const on = new Map();
    const hitCats = new Set();
    const add = (id, cls) => { if (byId.has(id)) { on.set(id, (on.get(id) || "") + " " + cls); hitCats.add(catOf(id).key); } };
    let route = null;
    if (mode === "sel") {
      const f = byId.get(S.sel);
      add(f.id, "self");
      f.uses.forEach(id => add(id, "uses"));
      f.usedBy.forEach(id => add(id, "usedby"));
    } else if (mode === "search") {
      const h = activeHit();
      if (h && h.kind === "j") { h.j.features.forEach((id, i) => add(id, i ? "stop" : "stop first")); route = h.j.features; }
      else results.forEach(r => { if (r.kind === "f") add(r.id, "found"); });
    } else if (mode === "cat") {
      catOf(S.sel).feats.forEach(f => add(f.id, "found"));
    } else if (mode === "j") {
      const j = jById.get(S.focus.slice(2));
      if (j) { j.features.forEach((id, i) => add(id, i ? "stop" : "stop first")); route = j.features; }
    } else if (mode === "l") {
      const l = laneBy.get(S.focus.slice(2));
      if (l) l.features.forEach(id => add(id, clashes[id] && clashes[id].includes(l.branch) ? "clash" : "lane"));
    } else if (mode === "planned") {
      entries.filter(f => f.status === "planned").forEach(f => add(f.id, "found"));
    } else if (mode === "stale") {
      entries.filter(f => f.stale.length).forEach(f => add(f.id, "stale"));
    } else if (mode === "away") {
      entries.filter(isAway).forEach(f => add(f.id, "found"));
    } else if (mode === "archived") {
      features.filter(f => f.status === "archived").forEach(f => add(f.id, "found"));
    }
    sheet.classList.toggle("mode", Boolean(mode));
    sheet.classList.toggle("show-archived", mode === "archived" || (mode === "sel" && byId.get(S.sel).status === "archived"));
    for (const el of sheet.querySelectorAll(".d")) {
      const extra = on.get(el.dataset.f);
      el.className = `${dotClass(byId.get(el.dataset.f))}${extra !== undefined ? " on" + extra : ""}`;
    }
    for (const el of sheet.querySelectorAll(".cat")) el.classList.toggle("hit", hitCats.has(el.dataset.cat));
    drawOverlay(mode, route);
  }

  function drawOverlay(mode, route) {
    const svg = $("overlay"), sheet = $("sheet");
    svg.setAttribute("width", sheet.scrollWidth);
    svg.setAttribute("height", sheet.scrollHeight);
    svg.innerHTML = "";
    const ring = $("ring");
    const ns = "http://www.w3.org/2000/svg";
    const paths = [];
    const curve = (a, b) => {
      const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
      const dx = b.x - a.x, dy = b.y - a.y;
      const bend = 0.18;
      return `M${a.x},${a.y} Q${mx - dy * bend},${my + dx * bend} ${b.x},${b.y}`;
    };
    if (mode === "sel") {
      const f = byId.get(S.sel);
      const me = centerOf(f.id);
      if (me) {
        const fr = $("field");
        if (me.y < fr.scrollTop + 20 || me.y > fr.scrollTop + fr.clientHeight - 20) fr.scrollTo({ top: Math.max(0, me.y - fr.clientHeight / 3), behavior: document.body.classList.contains("ready") ? "smooth" : "auto" });
        ring.style.transform = `translate(${me.x}px, ${me.y}px)`;
        ring.classList.add("show");
        if (!named || f.uses.length + f.usedBy.length <= 40) {
          for (const id of f.uses) { const o = centerOf(id); if (o) paths.push(["rel uses", curve(me, o)]); }
          for (const id of f.usedBy) { const o = centerOf(id); if (o) paths.push(["rel usedby", curve(o, me)]); }
        }
      } else ring.classList.remove("show");
    } else if (mode === "search" && activeFeature()) placeRing(activeFeature().id);
    else ring.classList.remove("show");
    const labels = [];
    if (route) {
      const stops = route.map((id, i) => ({ id, i, p: centerOf(id) })).filter(s => s.p);
      let run = 0;
      if (stops.length) stops[0].run = 0;
      if (stops.length > 1) {
        let d = `M${stops[0].p.x},${stops[0].p.y}`;
        for (let i = 1; i < stops.length; i++) {
          const a = stops[i - 1].p, b = stops[i].p;
          const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy);
          run += len;
          stops[i].run = run;
          if (!len) continue;
          let k = Math.max(named ? 22 : 15, len * 0.16);
          if (named && dy > 0) k = -k;
          d += ` Q${(a.x + b.x) / 2 + dy / len * k},${(a.y + b.y) / 2 - dx / len * k} ${b.x},${b.y}`;
        }
        paths.push(["route", d]);
      }
      const at = new Map();
      for (const s of stops) { if (!at.has(s.id)) at.set(s.id, { p: s.p, nums: [], run: s.run }); at.get(s.id).nums.push(s.i + 1); }
      const near = (p, dy) => stops.some(o => Math.abs(o.p.x - p.x) < 6 && Math.abs(o.p.y - (p.y + dy)) < 6);
      for (const { p, nums, run: r } of at.values()) {
        const side = named ? "left" : !near(p, -14) && !near(p, -12) ? "above" : !near(p, 14) && !near(p, 12) ? "below" : "left";
        labels.push({ p, side, text: nums.join(", "), delay: run ? 1 - Math.pow(1 - r / run, 0.4) : 0 });
      }
    }
    const animate = document.body.classList.contains("ready") && !matchMedia("(prefers-reduced-motion: reduce)").matches;
    for (const [cls, d] of paths) {
      const p = document.createElementNS(ns, "path");
      p.setAttribute("class", cls);
      p.setAttribute("d", d);
      svg.appendChild(p);
      if (animate) {
        const len = p.getTotalLength();
        p.style.strokeDasharray = len;
        p.style.strokeDashoffset = len;
        p.getBoundingClientRect();
        p.style.transition = `stroke-dashoffset ${cls === "route" ? 900 : 520}ms cubic-bezier(0.3, 0.7, 0.2, 1)`;
        p.style.strokeDashoffset = 0;
      }
    }
    for (const l of labels) {
      const t = document.createElementNS(ns, "text");
      t.setAttribute("class", "num");
      t.setAttribute("x", l.side === "left" ? l.p.x - 8 : l.p.x);
      t.setAttribute("y", l.side === "above" ? l.p.y - 7 : l.side === "below" ? l.p.y + 13 : l.p.y + 3.5);
      t.setAttribute("text-anchor", l.side === "left" ? "end" : "middle");
      t.textContent = l.text;
      if (animate) t.style.animationDelay = Math.round(l.delay * 900) + "ms";
      svg.appendChild(t);
    }
  }

  function placeRing(id) {
    const ring = $("ring"), c = centerOf(id);
    if (!c) { ring.classList.remove("show"); return; }
    ring.style.transform = `translate(${c.x}px, ${c.y}px)`;
    ring.classList.add("show");
  }

  function showTag(id) {
    const tag = $("tag");
    const f = byId.get(id);
    const c = f && !named ? centerOf(id) : null;
    if (!c) { tag.classList.remove("show"); return; }
    tag.innerHTML = `${esc(f.name)}`;
    tag.style.left = c.x + "px";
    tag.style.top = c.y + "px";
    tag.classList.add("show");
    const fieldW = $("field").clientWidth + $("field").scrollLeft;
    const w = tag.offsetWidth;
    let x = c.x;
    if (x + w / 2 > fieldW - 12) x = fieldW - 12 - w / 2;
    if (x - w / 2 < 12) x = 12 + w / 2;
    tag.style.left = x + "px";
  }

  /* Reader */
  function item(f, extra = "", num = "") {
    if (!f) return "";
    return `<button type="button" class="item" data-f="${esc(f.id)}">${num ? `<span class="num">${num}</span>` : ""}${symFor(f)}<span class="t"><b>${esc(f.name)}</b>${extra}</span></button>`;
  }
  function missing(id, num = "") {
    if (isCategoryRoot(id)) return `<button type="button" class="item" data-cat="${esc(catOf(id).key)}">${num ? `<span class="num">${num}</span>` : ""}<i class="sym all"></i><span class="t"><b>${esc(catOf(id).title)}</b><small>the whole part</small></span></button>`;
    return `<div class="item">${num ? `<span class="num">${num}</span>` : ""}<i class="sym ring"></i><span class="t"><b>${esc(id)}</b><small>not in the tree</small></span></div>`;
  }
  const catCaption = f => `<small>${esc(catOf(f.id).title)}</small>`;
  function featureList(ids, key, limit = 10, caption = catCaption) {
    if (!ids.length) return `<p class="quiet" style="margin:0;font-size:12px">None</p>`;
    const open = expanded.has(key);
    const shown = open ? ids : ids.slice(0, limit);
    let h = `<div class="list">${shown.map(id => byId.has(id) && !isCategoryRoot(id) ? item(byId.get(id), caption(byId.get(id))) : missing(id)).join("")}</div>`;
    if (ids.length > shown.length) h += `<button type="button" class="more" data-more="${esc(key)}">Show all ${ids.length}</button>`;
    return h;
  }
  const expanded = new Set();

  function stateLine(f) {
    const p = [];
    if (isAway(f)) p.push(`<span class="pill"><i class="sym away"></i>Built only on other branches</span>`);
    else p.push(`<span class="pill">${symFor(f)}${{ active: "Built", planned: "Planned", archived: "Archived" }[f.status] || esc(f.status)}</span>`);
    if (f.stale.length) p.push(`<span class="pill orange"><i class="sym orange"></i>May be stale</span>`);
    if (changingIn.has(f.id)) p.push(`<span class="pill ${clashes[f.id] ? "red" : "green"}"><i class="sym" style="background:currentColor"></i>Changing in ${esc(changingIn.get(f.id).join(" and "))}</span>`);
    if (f.confidence && f.confidence !== "high") p.push(`<span class="pill">Mapped with ${esc(f.confidence)} confidence</span>`);
    return `<div class="state">${p.join("")}</div>`;
  }

  function linkList(links) {
    if (!links || !links.length) return "";
    return `<h4>Links</h4><div class="links">` + links.map(l => {
      const kind = `<span class="k">${esc(l.kind || "link")}${l.note ? ` · ${esc(l.note)}` : ""}</span>`;
      if (!l.url) return `<p>${kind}${esc(l.path)} <span class="quiet">(not found)</span></p>`;
      const img = l.picture ? `<a href="${esc(l.url)}" target="_blank"><img src="${esc(l.url)}" alt="${esc(l.path)}" loading="lazy"></a>` : "";
      return `<p>${kind}${img}<a href="${esc(l.url)}" target="_blank">${esc(l.path)}</a></p>`;
    }).join("") + `</div>`;
  }

  function callouts(f) {
    let h = "";
    if (isAway(f)) h += `<p class="callout">Not in this checkout yet. Its code is on ${esc(branchesOf(f))}.</p>`;
    if (f.stale.length) h += `<p class="callout orange">${esc(f.stale.join("; "))}</p>`;
    if (f.message) h += `<p class="callout">${esc(f.message)}</p>`;
    if (f.unfinished) h += `<p class="callout">Unfinished: ${esc(f.unfinished)}</p>`;
    return h;
  }
  function notesBlock(f) {
    if (!f.notes) return "";
    const open = expanded.has("notes");
    let h = `<h4>How it works</h4><p class="notes${open ? "" : " clamp"}">${esc(f.notes)}</p>`;
    if (!open && f.notes.length > 300) h += `<button type="button" class="more" data-more="notes">More</button>`;
    return h;
  }
  function featurePage(f) {
    const c = catOf(f.id);
    let h = `<p class="eyebrow"><span>${esc(c.title)}</span><code>${esc(f.id)}</code></p><h2>${esc(f.name)}</h2>${stateLine(f)}`;
    h += callouts(f);
    if (f.description) h += `<p class="lede">${esc(f.description)}</p>`;
    h += notesBlock(f);
    h += `<h4><i class="k uses"></i>Uses ${f.uses.length ? `<span>${f.uses.length}</span>` : ""}</h4>${featureList(f.uses, "uses")}`;
    h += `<h4><i class="k usedby"></i>Used by ${f.usedBy.length ? `<span>${f.usedBy.length}</span>` : ""}</h4>${featureList(f.usedBy, "usedby")}`;
    if (f.journeys.length) {
      h += `<h4>Journeys</h4><div class="list">${f.journeys.map(id => jById.get(id)).filter(Boolean).map(j =>
        `<button type="button" class="item" data-focus="j:${esc(j.id)}"><i class="sym line${plannedIn(j) ? " planned" : ""}"></i><span class="t"><b>${esc(j.name)}</b></span></button>`).join("")}</div>`;
    }
    h += linkList(f.links);
    if (f.files.length) h += `<h4>Files</h4><ul class="code">${f.files.map(p => `<li>${esc(p)}</li>`).join("")}</ul>`;
    if (f.symbols.length) {
      const open = expanded.has("symbols");
      const shown = open ? f.symbols : f.symbols.slice(0, 6);
      const sameFile = f.files.length === 1;
      h += `<h4>Code symbols <span>${f.symbols.length}</span></h4><ul class="code">${shown.map(s => `<li>${esc(s.name)}${s.location && !(sameFile && s.location === f.files[0]) ? ` <span class="w">${esc(s.location)}</span>` : ""}</li>`).join("")}</ul>`;
      if (f.symbols.length > shown.length) h += `<button type="button" class="more" data-more="symbols">Show all ${f.symbols.length}</button>`;
    }
    if (f.elsewhere.length) h += `<h4>On other branches</h4><p class="notes">${esc(f.elsewhere.join("; "))}</p>`;
    return h;
  }

  function categoryPage(c) {
    const feats = c.feats.filter(f => f.status !== "archived");
    const planned = feats.filter(f => f.status === "planned").length;
    const away = feats.filter(isAway).length;
    let h = `<p class="eyebrow"><span>Part</span><code>${esc(c.key)}</code></p><h2>${esc(c.title)}</h2>`;
    h += `<p class="quiet" style="margin:0 0 12px">${plural(feats.length, "feature")}${planned ? `, ${planned} planned` : ""}${away ? `, ${away === feats.length ? "all" : away} built only on other branches` : ""}</p>`;
    if (c.root) h += callouts(c.root);
    if (c.root && c.root.description) h += `<p class="lede">${esc(c.root.description)}</p>`;
    if (c.root) h += notesBlock(c.root) + linkList(c.root.links);
    h += `<h4>Features</h4><div class="list">${feats.map(f => item(f, f.stale.length ? `<small class="orange">may be stale</small>` : "")).join("")}</div>`;
    return h;
  }

  function journeyPage(j) {
    const p = plannedIn(j);
    const miss = j.features.filter(id => !byId.has(id)).length;
    const gone = archivedIn(j);
    const broken = miss || gone;
    let status = j.status === "archived" ? "Archived" : !j.features.length ? "No features yet" : miss ? "Refers to a feature that isn't in the tree" : gone ? `Uses ${gone === 1 ? "an archived feature" : plural(gone, "archived feature")}` : p ? `${p} of ${j.features.length} still planned` : "Ready";
    const fine = !p && !broken && j.status !== "archived";
    let h = `<p class="eyebrow"><span>Journey</span><code>${esc(j.id)}</code></p><h2>${esc(j.name)}</h2>`;
    h += `<div class="state"><span class="pill${fine ? " green" : broken ? " red" : ""}"><i class="sym line${p ? " planned" : ""}"${fine || broken ? ' style="background:currentColor"' : ""}></i>${esc(status)}</span></div>`;
    if (j.description) h += `<p class="lede">${esc(j.description)}</p>`;
    if (j.purpose) h += `<h4>Why it exists</h4><p class="notes">${esc(j.purpose)}</p>`;
    if (j.steps.length) h += `<h4>How it goes</h4><ol class="steps">${j.steps.map(s => `<li>${esc(s)}</li>`).join("")}</ol>`;
    h += `<h4>Features, in order</h4><div class="list">${j.features.map((id, i) => byId.has(id) ? item(byId.get(id), catCaption(byId.get(id)), String(i + 1)) : missing(id, String(i + 1))).join("")}</div>`;
    h += linkList(j.links);
    return h;
  }

  function lanePage(l) {
    const mine = laneClashes(l);
    const label = { "in progress": "Changed in the last 24 hours", track: "A track: other lanes branch from it", parked: "Parked: not merged, nothing in the last 24 hours", "no changes": "No changes" }[l.state] || l.state;
    let h = `<p class="eyebrow"><span>Lane from ${esc(l.base)}</span></p><h2>${esc(l.branch)}</h2>`;
    h += `<div class="state"><span class="pill${l.state === "in progress" ? " green" : ""}"><i class="sym ${l.state === "in progress" ? "green" : l.state === "track" ? "ring" : "grey"}"></i>${esc(label)}</span>${mine.length ? `<span class="pill red"><i class="sym" style="background:currentColor"></i>${mine.length} shared with other lanes</span>` : ""}</div>`;
    h += `<p class="quiet" style="margin:0 0 6px;font-size:12px">${plural(l.commits, "commit")}, last active ${ago(l.lastActive)}${l.unmapped ? `. ${plural(l.unmapped, "changed file")} not in the tree` : ""}.</p>`;
    if (l.subject) h += `<p class="lede">${esc(l.subject)}</p>`;
    if (mine.length) {
      const others = new Map();
      for (const id of mine) for (const b of clashes[id]) if (b !== l.branch) { if (!others.has(b)) others.set(b, []); others.get(b).push(id); }
      for (const [b, ids] of others) {
        h += `<h4><i class="sym" style="background:var(--red);width:7px;height:7px"></i>Also changed in ${esc(b)} <span>${ids.length}</span></h4>${featureList(ids, "clash:" + b, 8)}`;
      }
    }
    const rest = l.features.filter(id => !mine.includes(id));
    h += `<h4><i class="sym green" style="width:7px;height:7px"></i>${mine.length ? "Changed only here" : "Changed"} <span>${rest.length}</span></h4>${featureList(rest, "lane", 12)}`;
    h += `<p class="hint">Read from git when the map was written, ${esc(D.generated)}.</p>`;
    return h;
  }

  function groupedList(list, captionFor) {
    const groups = new Map();
    for (const f of list) { const c = catOf(f.id); if (!groups.has(c)) groups.set(c, []); groups.get(c).push(f); }
    return [...groups.entries()].sort((a, b) => a[0].title.localeCompare(b[0].title)).map(([c, fs]) =>
      `<p class="subhead">${esc(c.title)}</p><div class="list">${fs.map(f => item(f, captionFor(f))).join("")}</div>`).join("");
  }

  function focusPage() {
    const [kind, id] = [S.focus.split(":")[0], S.focus.slice(2)];
    if (kind === "j" && jById.has(id)) return journeyPage(jById.get(id));
    if (kind === "l" && laneBy.has(id)) return lanePage(laneBy.get(id));
    if (S.focus === "planned") {
      const list = entries.filter(f => f.status === "planned");
      return `<p class="eyebrow">Planned</p><h2>${plural(list.length, "feature")} to build</h2><p class="quiet" style="margin:0 0 4px;font-size:12px">Chosen and described, with no code yet.</p>` + groupedList(list, () => "");
    }
    if (S.focus === "stale") {
      const list = entries.filter(f => f.stale.length);
      return `<p class="eyebrow">May be stale</p><h2>${plural(list.length, "entry", "entries")} to check</h2><p class="quiet" style="margin:0 0 4px;font-size:12px">A file is missing, a symbol wasn't found, or the files changed after the entry was written.</p>` +
        groupedList(list, f => `<small class="orange">${esc(f.stale[0])}${f.stale.length > 1 ? ` and ${f.stale.length - 1} more` : ""}</small>`);
    }
    if (S.focus === "away") {
      const list = entries.filter(isAway);
      return `<p class="eyebrow">Only on other branches</p><h2>${plural(list.length, "feature")} not in this checkout yet</h2><p class="quiet" style="margin:0 0 4px;font-size:12px">Built, with their code on branches that aren't merged here.</p>` +
        groupedList(list, f => `<small>${esc(branchesOf(f))}</small>`);
    }
    if (S.focus === "archived") {
      const list = features.filter(f => f.status === "archived");
      const gone = D.journeys.filter(j => j.status === "archived");
      let h = `<p class="eyebrow">Archived</p><h2>${plural(list.length + gone.length, "entry", "entries")} no longer used</h2>` + groupedList(list, () => "");
      if (gone.length) h += `<p class="subhead">Journeys</p><div class="list">${gone.map(j => `<button type="button" class="item" data-focus="j:${esc(j.id)}"><i class="sym line planned"></i><span class="t"><b>${esc(j.name)}</b></span></button>`).join("")}</div>`;
      return h;
    }
    return null;
  }

  function overviewPage() {
    if (!entries.length) {
      return `<h2 class="big">Nothing mapped yet</h2><p class="empty-note">Run /feature-tree:bootstrap to map an existing codebase, or /feature-tree:brainstorm to design something new.</p>`;
    }
    const built = entries.filter(f => f.status === "active").length;
    const js = journeys.filter(j => j.status !== "archived");
    const ready = js.filter(j => !plannedIn(j) && !archivedIn(j) && j.features.length && j.features.every(id => byId.has(id))).length;
    const nCats = catList.filter(c => c.feats.some(f => f.status !== "archived")).length;
    let h = `<p class="eyebrow">${esc(D.project)}</p><p class="big">${plural(entries.length, "feature")}</p>`;
    const builtText = counts.away ? `${built - counts.away} built here, ${counts.away} built only on other branches` : `${built} built`;
    h += `<p class="lede quiet">${builtText}${counts.planned ? ` and ${counts.planned} planned` : ""}, in ${plural(nCats, "part")}${js.length ? `, on ${plural(js.length, "journey")}, ${ready === js.length ? "all ready" : `${ready} of them ready`}` : ""}.</p>`;
    const facts = [];
    const moving = lanes.filter(l => l.state === "in progress");
    if (moving.length) {
      const nShared = Object.keys(clashes).length;
      facts.push(`<button type="button" class="item" data-focus="l:${esc(moving.sort((a, b) => b.lastActive - a.lastActive)[0].branch)}"><i class="sym green"></i><span class="t"><b>${plural(moving.length, "lane")} changed today</b><small>${nShared ? `${plural(nShared, "feature")} changed in more than one` : "No feature is changed in two of them"}</small></span></button>`);
    }
    if (facts.length) h += `<div class="facts list">${facts.join("")}</div>`;
    const load = entries.filter(f => f.usedBy.length >= 3).sort((a, b) => b.usedBy.length - a.usedBy.length).slice(0, 5);
    if (load.length && entries.length > 30) h += `<h4>Used most by other features</h4><div class="list">${load.map(f => item(f, `<small>used by ${f.usedBy.length}</small>`)).join("")}</div>`;
    return h;
  }

  function renderReader() {
    const reader = $("reader");
    let body, key, peek = false;
    const back = trail.length ? trail[trail.length - 1] : null;
    if (S.sel && byId.has(S.sel) && !isCategoryRoot(S.sel)) { body = featurePage(byId.get(S.sel)); key = "f:" + S.sel; }
    else if (S.sel && isCategoryRoot(S.sel)) { body = categoryPage(catOf(S.sel)); key = "c:" + S.sel; }
    else if (S.q && activeHit()) {
      const h = activeHit();
      body = h.kind === "j" ? journeyPage(h.j) : featurePage(h.f);
      key = (h.kind === "j" ? "q:" : "p:") + h.id; peek = true;
    }
    else if (hover && !S.focus && byId.has(hover)) { body = featurePage(byId.get(hover)); key = "p:" + hover; peek = true; }
    else if (S.focus && (body = focusPage())) key = "focus:" + S.focus;
    else { body = overviewPage(); key = "home"; }
    let bar = "";
    if (!peek && key !== "home") {
      let left = "";
      if (back) left = `<button type="button" data-back aria-label="Back"><svg width="8" height="12" viewBox="0 0 8 12" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M6 1L1.5 6 6 11"/></svg><span>${esc(labelOf(back))}</span></button>`;
      else if (S.sel && S.focus) left = `<button type="button" data-unsel><svg width="8" height="12" viewBox="0 0 8 12" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M6 1L1.5 6 6 11"/></svg><span>${esc(labelOf({ sel: "", focus: S.focus }))}</span></button>`;
      bar = `<div class="bar">${left || "<span></span>"}<button type="button" class="x" data-close aria-label="Close">×</button></div>`;
    }
    const dir = renderReader.dir || "";
    renderReader.dir = "";
    const fromPeek = lastPage === "p:" + key.slice(2);
    reader.innerHTML = `<div class="page${key !== lastPage && lastPage && !fromPeek ? " enter" : ""}${dir === "back" ? " back" : ""}${peek ? " peek" : ""}">${bar}${body}</div>`;
    if (key !== lastPage && !peek && !fromPeek) reader.scrollTop = 0;
    lastPage = key;
  }
  function labelOf(st) {
    if (st.sel && byId.has(st.sel)) return isCategoryRoot(st.sel) ? catOf(st.sel).title : byId.get(st.sel).name;
    if (st.focus.startsWith("j:") && jById.has(st.focus.slice(2))) return jById.get(st.focus.slice(2)).name;
    if (st.focus.startsWith("l:")) return st.focus.slice(2);
    return { planned: "Planned", stale: "May be stale", away: "Only on other branches", archived: "Archived" }[st.focus] || "Overview";
  }

  function render(opts = {}) {
    $("nav").innerHTML = renderNav();
    if (opts.sheet) renderSheet();
    paintField();
    renderReader();
    save();
  }

  function go(next) {
    trail.push({ sel: S.sel, focus: S.focus });
    if (trail.length > 50) trail.shift();
    Object.assign(S, next);
    expanded.clear();
    hover = "";
    clearTimeout(dwell);
    $("tag").classList.remove("show");
    render();
  }

  /* Events */
  document.addEventListener("click", e => {
    const t = e.target.closest("[data-f],[data-focus],[data-cat],[data-more],[data-back],[data-close],[data-unsel]");
    if (!t) {
      if (e.target.closest("#field") && hover && !S.sel && !S.focus) { hover = ""; renderReader(); return; }
      if (e.target.closest("#field") && (S.sel || S.focus)) {
        trail = [];
        if (S.sel) S.sel = ""; else S.focus = "";
        renderReader.dir = "back";
        render();
      }
      return;
    }
    if (t.dataset.more) { expanded.add(t.dataset.more); renderReader(); return; }
    hover = "";
    if (t.hasAttribute("data-back")) {
      const prev = trail.pop();
      Object.assign(S, prev); expanded.clear(); renderReader.dir = "back"; render(); return;
    }
    if (t.hasAttribute("data-unsel")) { trail = []; S.sel = ""; renderReader.dir = "back"; render(); return; }
    if (t.hasAttribute("data-close")) { trail = []; S.sel = ""; S.focus = ""; renderReader.dir = "back"; render(); return; }
    if (t.dataset.f !== undefined) {
      if (t.closest(".results")) { go({ sel: t.dataset.f }); return; }
      if (S.sel === t.dataset.f) return;
      go({ sel: t.dataset.f });
    } else if (t.dataset.cat !== undefined) {
      const c = cats.get(t.dataset.cat);
      if (c && c.root && !c.single) go({ sel: c.root.id });
    } else if (t.dataset.focus !== undefined) {
      trail = [];
      Object.assign(S, { focus: t.dataset.focus, sel: "", q: "" });
      $("q").value = "";
      expanded.clear();
      render();
    }
  });

  const field = $("field");
  let dwell = 0;
  field.addEventListener("mouseover", e => {
    const t = e.target.closest(".d");
    if (!t) return;
    showTag(t.dataset.f);
    clearTimeout(dwell);
    const id = t.dataset.f;
    if (!S.sel && !S.focus && !S.q && hover !== id) {
      dwell = setTimeout(() => { if (!S.sel && !S.focus && !S.q) { hover = id; renderReader(); } }, hover ? 260 : 340);
    }
  });
  field.addEventListener("mouseleave", () => { clearTimeout(dwell); $("tag").classList.remove("show"); });
  field.addEventListener("mouseout", e => {
    if (!e.relatedTarget || !e.relatedTarget.closest || !e.relatedTarget.closest(".d")) { clearTimeout(dwell); $("tag").classList.remove("show"); }
  });
  $("reader").addEventListener("mouseover", e => {
    const t = e.target.closest("[data-f]");
    if (t) showTag(t.dataset.f); else $("tag").classList.remove("show");
  });
  $("nav").addEventListener("mouseover", e => {
    const t = e.target.closest(".results [data-f]");
    if (t) showTag(t.dataset.f);
  });
  $("reader").addEventListener("mouseleave", () => $("tag").classList.remove("show"));

  const q = $("q");
  q.addEventListener("input", () => {
    S.q = q.value.trim(); active = 0;
    $("nav").innerHTML = renderNav();
    paintField(); renderReader(); save();
    if (activeFeature()) showTag(activeFeature().id); else $("tag").classList.remove("show");
  });
  q.addEventListener("keydown", e => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      active = Math.max(0, Math.min(Math.min(results.length, 60) - 1, active + (e.key === "ArrowDown" ? 1 : -1)));
      $("nav").innerHTML = renderNav();
      const el = $("nav").querySelector(".results .active");
      if (el) el.scrollIntoView({ block: "nearest" });
      paintField();
      if (activeFeature()) showTag(activeFeature().id); else $("tag").classList.remove("show");
      renderReader();
    } else if (e.key === "Enter" && activeHit()) {
      const h = activeHit();
      if (h.kind === "j") { trail = []; Object.assign(S, { focus: "j:" + h.id, sel: "", q: "" }); q.value = ""; q.blur(); expanded.clear(); $("tag").classList.remove("show"); render(); }
      else go({ sel: h.id });
    } else if (e.key === "Escape") {
      e.stopPropagation();
      q.value = ""; S.q = ""; q.blur(); $("tag").classList.remove("show"); render();
    }
  });
  document.addEventListener("keydown", e => {
    if (e.target === q) return;
    if (e.key === "Escape") {
      if (S.sel) { trail = []; S.sel = ""; renderReader.dir = "back"; render(); }
      else if (S.focus) { S.focus = ""; renderReader.dir = "back"; render(); }
      else if (hover) { hover = ""; renderReader(); }
      return;
    }
    if ((e.key === "/" && !e.metaKey) || (e.key === "f" && e.metaKey)) { e.preventDefault(); q.focus(); q.select(); return; }
    if ((e.key === "[" && e.metaKey) || (e.key === "Backspace" && trail.length)) {
      if (trail.length) { e.preventDefault(); Object.assign(S, trail.pop()); renderReader.dir = "back"; render(); }
      return;
    }
    if (e.key.length === 1 && !e.metaKey && !e.ctrlKey && !e.altKey && /\S/.test(e.key) && !e.target.closest("input,textarea")) q.focus();
  });
  let rt;
  window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => { layout(); paintField(); }, 80); });
  const KEEP = "feature-tree-map:" + location.pathname;
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") {
      try {
        sessionStorage.setItem(KEEP, JSON.stringify({
          trail, expanded: [...expanded], nav: $("nav").scrollTop, reader: $("reader").scrollTop, field: $("field").scrollTop,
        }));
      } catch (err) { /* storage can be unavailable for file:// pages */ }
    } else location.reload();
  });
  let kept = null;
  try { kept = JSON.parse(sessionStorage.getItem(KEEP) || "null"); sessionStorage.removeItem(KEEP); } catch (err) { kept = null; }
  if (kept) { trail = Array.isArray(kept.trail) ? kept.trail : []; (kept.expanded || []).forEach(k => expanded.add(k)); }

  $("title").textContent = D.project;
  $("updated").textContent = `Updated ${D.generated}`;
  q.value = S.q;
  render({ sheet: true });
  if (kept) { $("nav").scrollTop = kept.nav || 0; $("field").scrollTop = kept.field || 0; $("reader").scrollTop = kept.reader || 0; }
  if (S.q && activeFeature()) showTag(activeFeature().id);
  requestAnimationFrame(() => requestAnimationFrame(() => document.body.classList.add("ready")));
})();
</script>
</body>
</html>
"""
