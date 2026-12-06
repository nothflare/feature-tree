# feature_tree/visual.py
"""The visual map: one self-contained HTML file showing the feature tree.

Journeys are drawn as transit lines and features as their stations, so the owner
can see at a glance what is built, what is planned and what may be stale.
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
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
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
  --paper: #F3F5F8;
  --surface: #FFFFFF;
  --ink: #14213D;
  --ink-2: #4A5873;
  --hair: #D5DBE5;
  --built: #1F7A4D;
  --stale: #C77D00;
  --archived: #A3ACB9;
  --focus: #0B6FBF;
  --font: "Avenir Next", "Avenir", "Segoe UI", system-ui, sans-serif;
  --mono: ui-monospace, "SF Mono", Menlo, Consolas, monospace;
}
* { box-sizing: border-box; }
html, body { margin: 0; }
body {
  background: var(--paper);
  color: var(--ink);
  font: 15px/1.5 var(--font);
  -webkit-font-smoothing: antialiased;
}
button { font: inherit; color: inherit; }
:focus-visible { outline: 2px solid var(--focus); outline-offset: 2px; }

.page { display: grid; grid-template-columns: minmax(0, 1fr) auto; min-height: 100vh; }
.main { padding: 40px 48px 64px; min-width: 0; }

header h1 {
  margin: 0;
  font-size: 44px;
  line-height: 1.05;
  font-weight: 700;
  letter-spacing: -0.02em;
}
header .summary { margin: 10px 0 0; font-size: 17px; color: var(--ink-2); max-width: 70ch; }
header .summary strong { color: var(--stale); font-weight: 600; }

.controls { display: flex; flex-wrap: wrap; align-items: center; gap: 12px 20px; margin: 28px 0 32px; }
.switch { display: inline-flex; border: 1px solid var(--hair); border-radius: 999px; padding: 3px; background: var(--surface); }
.switch button {
  border: 0; background: none; padding: 6px 16px; border-radius: 999px; cursor: pointer;
  font-weight: 600; color: var(--ink-2);
}
.switch button[aria-pressed="true"] { background: var(--ink); color: #fff; }
.search {
  flex: 1 1 220px; max-width: 320px; border: 1px solid var(--hair); border-radius: 999px;
  padding: 8px 16px; font: inherit; background: var(--surface); color: var(--ink);
}
.toggle { display: inline-flex; align-items: center; gap: 8px; color: var(--ink-2); cursor: pointer; }

/* Stations: the glyph shows the state */
.glyph {
  flex: none; display: inline-block; width: 14px; height: 14px; border-radius: 50%;
  border: 3px solid var(--line, var(--ink-2)); background: var(--surface); position: relative;
}
.glyph.active { background: var(--built); border-color: var(--built); }
.glyph.archived { border-color: var(--archived); background: var(--surface); }
.glyph.archived::after {
  content: ""; position: absolute; left: -3px; right: -3px; top: 50%; height: 2px;
  background: var(--archived); transform: rotate(-45deg);
}
.glyph.interchange { width: 22px; border-radius: 7px; }
.glyph.stale { box-shadow: 0 0 0 3px var(--paper), 0 0 0 5px var(--stale); }
.glyph.unfinished { border-style: dashed; }
.glyph.changing::before {
  content: ""; position: absolute; top: -6px; right: -6px; width: 8px; height: 8px; border-radius: 50%;
  background: var(--ink); border: 2px solid var(--paper);
}

/* Lanes */
.lanes-note { color: var(--ink-2); margin: 0 0 20px; max-width: 70ch; }
.clash-note { border-left: 4px solid var(--stale); background: #FFF6E5; padding: 10px 14px; margin: 0 0 28px; max-width: 80ch; }
.clash-note button { border: 0; background: none; padding: 0; font-weight: 600; cursor: pointer; text-decoration: underline; text-underline-offset: 3px; }
.track-row { margin: 0 0 32px; padding: 0 0 20px; border-bottom: 1px solid var(--hair); }
.track-row h2, .lane h2, .parked h2 { margin: 0; font-size: 19px; font-weight: 700; }
.track-row p, .lane p { margin: 4px 0 0; color: var(--ink-2); }
.lanes-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 36px 40px; margin-bottom: 40px; }
.lane .subject { color: var(--ink); font-style: italic; margin: 8px 0 12px; }
.lane ul, .track-row ul, .parked ul { list-style: none; margin: 10px 0 0; padding: 0; border-top: 1px solid var(--hair); }
.chip.clash { box-shadow: inset 4px 0 0 var(--stale); padding-left: 12px; }
details summary { cursor: pointer; color: var(--ink-2); margin-top: 8px; }
.parked { margin: 0 0 24px; }
.parked > p { color: var(--ink-2); margin: 4px 0 8px; }
.lanes-view .glyph.changing::before { display: none; }

/* Journeys as lines */
.journey { margin: 0 0 40px; }
.journey-head { display: flex; align-items: baseline; gap: 14px; flex-wrap: wrap; }
.journey-name {
  border: 0; background: none; padding: 0; cursor: pointer; text-align: left;
  font-size: 19px; font-weight: 700;
}
.journey-name::before {
  content: ""; display: inline-block; width: 28px; height: 6px; border-radius: 3px;
  background: var(--line); margin-right: 10px; vertical-align: middle;
}
.readiness { color: var(--ink-2); }
.readiness.ready { color: var(--built); font-weight: 600; }
.track { display: flex; overflow-x: auto; padding: 18px 4px 6px; }
.stop {
  position: relative; flex: 0 0 132px; display: flex; flex-direction: column; align-items: center;
  gap: 10px; border: 0; background: none; padding: 0 6px; cursor: pointer; text-align: center;
}
.stop::before {
  content: ""; position: absolute; top: 5px; left: -50%; width: 100%; height: 6px;
  background: var(--line); z-index: 0;
}
.stop:first-child::before { display: none; }
.stop.planned::before {
  background: repeating-linear-gradient(90deg, var(--line) 0 10px, transparent 10px 16px);
}
.stop .glyph { z-index: 1; width: 16px; height: 16px; }
.stop .glyph.interchange { width: 26px; }
.stop .label { font-size: 13px; font-weight: 600; line-height: 1.3; }
.stop .id { font-size: 12px; color: var(--ink-2); }
.missing-stop .label { color: var(--ink-2); font-style: italic; }

/* Features grouped */
.groups { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 36px 40px; }
.group h2 { margin: 0; font-size: 18px; font-weight: 700; display: flex; align-items: center; gap: 10px; }
.group h2 .swatch { width: 22px; height: 6px; border-radius: 3px; background: var(--line); }
.group .about { margin: 4px 0 0; color: var(--ink-2); font-size: 14px; }
.group .count { margin: 2px 0 12px; color: var(--ink-2); font-size: 13px; }
.group ul { list-style: none; margin: 0; padding: 0; border-top: 1px solid var(--hair); }
.chip {
  display: flex; align-items: center; gap: 12px; width: 100%; border: 0; border-bottom: 1px solid var(--hair);
  background: none; padding: 9px 4px; cursor: pointer; text-align: left;
}
.chip .text { display: flex; flex-direction: column; min-width: 0; }
.chip .label { font-weight: 600; line-height: 1.3; }
.chip .id { font-size: 12px; color: var(--ink-2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.chip:hover .label, .stop:hover .label { text-decoration: underline; text-underline-offset: 3px; }

/* Relations on hover */
.relating .chip, .relating .stop { opacity: 0.28; }
.relating .is-focus, .relating .is-uses, .relating .is-used-by { opacity: 1; }
.is-uses .label::after { content: " is used"; font-weight: 400; color: var(--ink-2); font-size: 12px; }
.is-used-by .label::after { content: " uses it"; font-weight: 400; color: var(--ink-2); font-size: 12px; }
.dim { opacity: 0.25; }
.hidden { display: none !important; }

.empty { max-width: 60ch; font-size: 17px; color: var(--ink-2); }
.unplaced { margin-top: 48px; }

/* Detail panel */
.panel {
  width: 440px; background: var(--surface); border-left: 1px solid var(--hair);
  padding: 36px 32px 48px; position: sticky; top: 0; height: 100vh; overflow-y: auto;
}
.panel[hidden] { display: none; }
.panel .close {
  float: right; border: 1px solid var(--hair); background: var(--surface); border-radius: 999px;
  padding: 4px 14px; cursor: pointer; color: var(--ink-2);
}
.panel h2 { margin: 0 0 2px; font-size: 26px; line-height: 1.15; font-weight: 700; letter-spacing: -0.01em; }
.panel .pid { color: var(--ink-2); margin: 0 0 14px; }
.panel .state { display: flex; align-items: center; gap: 10px; margin: 0 0 16px; font-weight: 600; }
.panel h3 { margin: 22px 0 6px; font-size: 14px; font-weight: 700; color: var(--ink-2); }
.panel p { margin: 0 0 10px; max-width: 62ch; }
.panel .warn {
  border-left: 4px solid var(--stale); background: #FFF6E5; padding: 10px 14px; margin: 0 0 16px;
}
.panel .message { border-left: 4px solid var(--ink); background: var(--paper); padding: 10px 14px; margin: 0 0 16px; }
.panel ul.code { list-style: none; margin: 0; padding: 0; font: 12.5px/1.6 var(--mono); }
.panel ul.code li { overflow-wrap: anywhere; }
.panel ul.code .where { color: var(--ink-2); }
.panel ol { margin: 0; padding-left: 22px; }
.panel .linked { margin: 0 0 14px; }
.panel .linked a { color: var(--ink); text-underline-offset: 3px; }
.panel .linked .kind { color: var(--ink-2); }
.panel .linked img {
  display: block; max-width: 100%; max-height: 260px; margin: 6px 0 4px;
  border: 1px solid var(--hair); border-radius: 6px; background: var(--paper);
}
.panel .links { display: flex; flex-direction: column; }
.panel .links .chip { padding: 7px 2px; }

footer.legend {
  display: flex; flex-wrap: wrap; gap: 10px 26px; margin-top: 56px; padding-top: 18px;
  border-top: 1px solid var(--hair); color: var(--ink-2); font-size: 13px;
}
footer.legend span { display: inline-flex; align-items: center; gap: 8px; }
footer.legend .line-sample { width: 34px; height: 6px; border-radius: 3px; background: var(--ink-2); }
footer.legend .line-sample.planned {
  background: repeating-linear-gradient(90deg, var(--ink-2) 0 8px, transparent 8px 13px);
}

@media (max-width: 900px) {
  .page { grid-template-columns: 1fr; }
  .main { padding: 28px 20px 48px; }
  header h1 { font-size: 34px; }
  .panel {
    position: fixed; left: 0; right: 0; bottom: 0; top: auto; width: auto; height: auto; max-height: 72vh;
    border-left: 0; border-top: 1px solid var(--hair); box-shadow: 0 -8px 24px rgba(20, 33, 61, 0.12);
    padding: 24px 20px 32px;
  }
}
@media (prefers-reduced-motion: no-preference) {
  .panel:not([hidden]) { animation: panel-in 160ms ease-out; }
  @keyframes panel-in { from { transform: translateX(12px); opacity: 0.6; } }
}
</style>
</head>
<body>
<div class="page">
  <div class="main">
    <header>
      <h1 id="title"></h1>
      <p class="summary" id="summary"></p>
    </header>
    <div class="controls">
      <div class="switch" role="group" aria-label="View">
        <button type="button" data-view="journeys">Journeys</button>
        <button type="button" data-view="features">Features</button>
        <button type="button" data-view="lanes" id="lanes-button">Lanes</button>
      </div>
      <div class="switch" role="group" aria-label="Group features" id="grouping">
        <button type="button" data-group="category">By category</button>
        <button type="button" data-group="journey">By journey</button>
      </div>
      <input class="search" id="search" type="search" placeholder="Find a feature" aria-label="Find a feature">
      <label class="toggle"><input type="checkbox" id="archived"> Show archived</label>
    </div>
    <div id="view"></div>
    <footer class="legend" aria-label="Legend">
      <span><i class="glyph active"></i>Built</span>
      <span><i class="glyph"></i>Planned</span>
      <span><i class="glyph active stale"></i>May be stale</span>
      <span><i class="glyph unfinished"></i>Unfinished work</span>
      <span><i class="glyph archived"></i>Archived</span>
      <span><i class="glyph active interchange"></i>On several journeys</span>
      <span><i class="glyph active changing"></i>Being changed in a lane</span>
      <span><i class="line-sample planned"></i>Not built yet</span>
      <span id="generated"></span>
    </footer>
  </div>
  <aside class="panel" id="panel" hidden aria-live="polite"></aside>
</div>
<script type="application/json" id="data">__DATA__</script>
<script>
(function () {
  const D = JSON.parse(document.getElementById("data").textContent);
  const LINE_COLORS = ["#0B6FBF", "#D1343F", "#1B998B", "#7B4FB4", "#D99A00", "#2E4A7D", "#C2477F", "#5B8C2A"];
  const byId = new Map(D.features.map(f => [f.id, f]));
  const journeyById = new Map(D.journeys.map(j => [j.id, j]));
  const colorOf = new Map(D.journeys.map((j, i) => [j.id, LINE_COLORS[i % LINE_COLORS.length]]));

  const state = Object.assign(
    { view: D.journeys.some(j => j.status !== "archived") ? "journeys" : "features",
      group: "category", q: "", archived: false, sel: "" },
    Object.fromEntries(new URLSearchParams(location.hash.slice(1))));
  state.archived = state.archived === true || state.archived === "1";

  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
  const visible = f => state.archived || f.status !== "archived";
  const lanes = D.lanes || [];
  const clashes = D.clashes || {};
  const changingIn = new Map();
  for (const l of lanes) if (l.state === "in progress") for (const id of l.features) {
    if (!changingIn.has(id)) changingIn.set(id, []);
    changingIn.get(id).push(l);
  }
  const ago = t => {
    if (!t) return "no activity";
    const s = Date.now() / 1000 - t;
    if (s < 90) return "just now";
    if (s < 3600) return `${Math.floor(s / 60)} min ago`;
    if (s < 48 * 3600) return `${Math.floor(s / 3600)} h ago`;
    return `${Math.floor(s / 86400)} days ago`;
  };

  function saveState() {
    const p = new URLSearchParams({ view: state.view, group: state.group });
    if (state.q) p.set("q", state.q);
    if (state.archived) p.set("archived", "1");
    if (state.sel) p.set("sel", state.sel);
    history.replaceState(null, "", "#" + p.toString());
  }

  function glyphClass(f) {
    const c = ["glyph", f.status];
    if (f.stale && f.stale.length) c.push("stale");
    if (f.unfinished) c.push("unfinished");
    if (f.journeys && f.journeys.length > 1) c.push("interchange");
    if (changingIn.has(f.id)) c.push("changing");
    return c.join(" ");
  }

  function stateText(f) {
    const base = { active: "Built and working", planned: "Planned, not built yet", archived: "Archived, no longer used" }[f.status] || f.status;
    return f.unfinished ? `${base}. Unfinished work: ${f.unfinished}.` : base + ".";
  }

  function matches(f) {
    if (!state.q) return true;
    const q = state.q.toLowerCase();
    return [f.id, f.name, f.description, f.notes, ...f.files, ...f.symbols.map(s => s.name)]
      .some(v => String(v || "").toLowerCase().includes(q));
  }

  function chip(f, extra = "") {
    return `<li><button type="button" class="chip ${extra}" data-feature="${esc(f.id)}"
      aria-label="${esc(f.name)}, ${esc(stateText(f))}${f.stale.length ? " May be stale." : ""}">
      <i class="${glyphClass(f)}"></i><span class="text"><span class="label">${esc(f.name)}</span>
      <span class="id">${esc(f.id)}</span></span></button></li>`;
  }

  function readiness(j) {
    const feats = j.features.map(id => byId.get(id));
    if (!feats.length) return { text: "No features yet", ready: false };
    if (feats.some(f => !f)) return { text: "Refers to a feature that doesn't exist", ready: false };
    const archived = feats.filter(f => f.status === "archived").length;
    if (archived) return { text: `Broken: uses ${plural(archived, "archived feature")}`, ready: false };
    const planned = feats.filter(f => f.status === "planned").length;
    if (planned) return { text: `${planned} of ${feats.length} features still planned`, ready: false };
    return { text: "Ready", ready: true };
  }

  function renderSummary() {
    const shown = D.features.filter(f => f.status !== "archived");
    const built = shown.filter(f => f.status === "active").length;
    const journeys = D.journeys.filter(j => j.status !== "archived").length;
    const stale = shown.filter(f => f.stale.length).length;
    let text = `${plural(shown.length, "feature")}, ${built} built, on ${plural(journeys, "journey")}.`;
    if (stale) text += ` <strong>${stale === 1 ? "1 entry" : stale + " entries"} may be stale.</strong>`;
    document.getElementById("title").textContent = D.project;
    document.getElementById("summary").innerHTML = shown.length ? text :
      "This feature tree is empty. Run /feature-tree:bootstrap to map an existing codebase, or /feature-tree:brainstorm to design something new.";
    document.getElementById("generated").textContent = `Updated ${D.generated}`;
  }

  function renderJourneys() {
    const journeys = D.journeys.filter(j => state.archived || j.status !== "archived");
    if (!journeys.length) {
      return `<p class="empty">No journeys yet. Journeys show how features connect into what people do with the product. Add workflows and they appear here as lines.</p>` + unplaced();
    }
    return journeys.map(j => {
      const r = readiness(j);
      const stops = j.features.map(id => {
        const f = byId.get(id);
        if (!f) return `<div class="stop missing-stop"><i class="glyph"></i><span class="label">${esc(id)}</span><span class="id">not in the tree</span></div>`;
        if (!visible(f)) return "";
        const dim = matches(f) ? "" : " dim";
        return `<button type="button" class="stop ${f.status}${dim}" data-feature="${esc(f.id)}"
          aria-label="${esc(f.name)}, ${esc(stateText(f))}"><i class="${glyphClass(f)}"></i>
          <span class="label">${esc(f.name)}</span><span class="id">${esc(f.id)}</span></button>`;
      }).join("");
      return `<section class="journey" style="--line:${colorOf.get(j.id)}">
        <div class="journey-head"><button type="button" class="journey-name" data-journey="${esc(j.id)}">${esc(j.name)}</button>
        <span class="readiness ${r.ready ? "ready" : ""}">${esc(r.text)}</span></div>
        <div class="track">${stops}</div></section>`;
    }).join("") + unplaced();
  }

  function unplaced() {
    const loose = D.features.filter(f => visible(f) && !f.journeys.length && matches(f));
    if (!loose.length || !D.journeys.length) return "";
    return `<section class="unplaced group"><h2>Not on any journey</h2>
      <p class="count">${plural(loose.length, "feature")}</p><ul>${loose.map(f => chip(f)).join("")}</ul></section>`;
  }

  function renderFeatures() {
    const groups = new Map();
    const add = (key, f) => { if (!groups.has(key)) groups.set(key, []); groups.get(key).push(f); };
    const shown = D.features.filter(visible);
    if (state.group === "journey") {
      for (const j of D.journeys) if (state.archived || j.status !== "archived") groups.set("j:" + j.id, []);
      for (const f of shown) {
        if (f.journeys.length) f.journeys.forEach(id => add("j:" + id, f));
        else add("none", f);
      }
    } else {
      for (const f of shown) add(f.id.split(".")[0], f);
    }
    const html = [...groups.entries()].map(([key, feats]) => {
      let title, about = "", style = "", swatch = "", subtitle = "";
      if (key.startsWith("j:")) {
        const j = journeyById.get(key.slice(2));
        title = j.name; style = `style="--line:${colorOf.get(j.id)}"`; swatch = `<i class="swatch"></i>`;
        about = j.description;
      } else if (key === "none") {
        title = "Not on any journey";
      } else {
        const parent = byId.get(key);
        title = parent ? parent.name : key.charAt(0) + key.slice(1).toLowerCase().replace(/_/g, " ");
        subtitle = key;
        if (parent) { about = parent.description; feats = feats.filter(f => f.id !== key); }
      }
      const listed = feats.filter(matches);
      if (state.q && !listed.length) return "";
      const planned = feats.filter(f => f.status === "planned").length;
      const count = plural(feats.length, "feature") + (planned ? `, ${planned} planned` : "");
      return `<section class="group" ${style}><h2>${swatch}${esc(title)}</h2>
        ${about ? `<p class="about">${esc(about)}</p>` : ""}<p class="count">${count}${subtitle ? `, IDs start with ${esc(subtitle)}` : ""}</p>
        <ul>${feats.map(f => chip(f, matches(f) ? "" : "dim")).join("")}</ul></section>`;
    }).join("");
    return html ? `<div class="groups">${html}</div>` : `<p class="empty">Nothing matches “${esc(state.q)}”.</p>`;
  }

  function renderLanes() {
    if (!lanes.length) return `<p class="empty">No lanes. Lanes are the repository's other git worktrees; when there are some, this view shows which features each one is changing.</p>`;
    const chips = (ids) => ids.map(id => byId.get(id)).filter(Boolean)
      .map(f => chip(f, clashes[f.id] ? "clash" : "")).join("");
    const commits = n => plural(n, "commit");
    let out = `<p class="lanes-note">Read from git when the map was last written (${esc(D.generated)}). Nothing here is recorded by agents. Ask Claude for the map again to see newer changes.</p>`;
    const clashIds = Object.keys(clashes);
    if (clashIds.length) {
      out += `<p class="clash-note">Changed in more than one lane: ${clashIds.map(id =>
        `<button type="button" data-feature="${esc(id)}">${esc(byId.get(id) ? byId.get(id).name : id)}</button> (${esc(clashes[id].join(", "))})`).join("; ")}.</p>`;
    }
    for (const t of lanes.filter(l => l.state === "track")) {
      out += `<section class="track-row"><h2>${esc(t.branch)}</h2>
        <p>Track, from ${esc(t.base)}. ${commits(t.commits)}, last active ${ago(t.lastActive)}. ${plural(t.features.length, "feature")} changed since ${esc(t.base)}; ${plural(t.children, "lane")} created from it.</p>
        ${t.features.length ? `<details><summary>Show the features</summary><ul>${chips(t.features)}</ul></details>` : ""}</section>`;
    }
    const active = lanes.filter(l => l.state === "in progress");
    out += active.length ? `<div class="lanes-grid">${active.map(l => `<section class="lane"><h2>${esc(l.branch)}</h2>
        <p>From ${esc(l.base)}. ${commits(l.commits)}, last active ${ago(l.lastActive)}.</p>
        ${l.subject ? `<p class="subject">“${esc(l.subject)}”</p>` : ""}
        <ul>${chips(l.features)}</ul>
        ${l.unmapped ? `<p>${plural(l.unmapped, "changed file")} not in the tree.</p>` : ""}</section>`).join("")}</div>`
      : `<p class="empty">No lane has changed anything in the last 24 hours.</p>`;
    const parked = lanes.filter(l => l.state === "parked");
    if (parked.length) {
      out += `<section class="parked"><h2>Parked</h2><p>Changes not merged, and nothing in the last 24 hours.</p>
        ${parked.map(l => `<details><summary>${esc(l.branch)}, from ${esc(l.base)}: ${plural(l.features.length, "feature")}, last active ${ago(l.lastActive)}</summary><ul>${chips(l.features)}</ul></details>`).join("")}</section>`;
    }
    const idle = lanes.filter(l => l.state === "no changes");
    if (idle.length) out += `<p class="lanes-note">No changes: ${esc(idle.map(l => l.branch).join(", "))}.</p>`;
    return `<div class="lanes-view">${out}</div>`;
  }

  function list(items, render) {
    return items.length ? `<div class="links"><ul style="list-style:none;margin:0;padding:0">${items.map(render).join("")}</ul></div>` : "<p>None</p>";
  }

  function featureLink(id) {
    const f = byId.get(id);
    return f ? chip(f) : `<li><span class="chip"><i class="glyph"></i><span class="text"><span class="label">${esc(id)}</span><span class="id">not in the tree</span></span></span></li>`;
  }

  function journeyLink(id) {
    const j = journeyById.get(id);
    if (!j) return "";
    return `<li><button type="button" class="chip" data-journey="${esc(j.id)}" style="--line:${colorOf.get(j.id)}">
      <i class="glyph active" style="background:var(--line);border-color:var(--line)"></i>
      <span class="text"><span class="label">${esc(j.name)}</span><span class="id">${esc(j.id)}</span></span></button></li>`;
  }

  function linkList(links) {
    if (!links.length) return "";
    return `<h3>Links</h3>` + links.map(l => {
      const kind = `<span class="kind">${esc(l.kind || "link")}${l.note ? `, ${esc(l.note)}` : ""}</span>`;
      if (!l.url) return `<p class="linked">${kind}<br>${esc(l.path)} (not found)</p>`;
      const img = l.picture ? `<a href="${esc(l.url)}"><img src="${esc(l.url)}" alt="${esc((l.kind || "picture") + ": " + l.path)}" loading="lazy"></a>` : "";
      return `<p class="linked">${kind}${img}${img ? "" : "<br>"}<a href="${esc(l.url)}">${esc(l.path)}</a></p>`;
    }).join("");
  }

  function renderPanel() {
    const panel = document.getElementById("panel");
    const [kind, id] = state.sel ? [state.sel.slice(0, 1), state.sel.slice(2)] : [];
    const close = `<button type="button" class="close" data-close>Close</button>`;
    if (kind === "f" && byId.has(id)) {
      const f = byId.get(id);
      panel.innerHTML = `${close}<h2>${esc(f.name)}</h2><p class="pid">${esc(f.id)}${f.confidence ? `, mapped with ${esc(f.confidence.toLowerCase())} confidence` : ""}</p>
        <p class="state"><i class="${glyphClass(f)}"></i>${esc(stateText(f))}</p>
        ${f.stale.length ? `<p class="warn">May be stale: ${esc(f.stale.join("; "))}.</p>` : ""}
        ${f.elsewhere.length ? `<p class="message">Not in this checkout yet, ${esc(f.elsewhere.join("; "))}.</p>` : ""}
        ${f.message ? `<p class="message">Note for whoever works on it next: ${esc(f.message)}</p>` : ""}
        ${changingIn.has(f.id) ? `<p class="message">Being changed in ${esc(changingIn.get(f.id).map(l => `${l.branch} (last active ${ago(l.lastActive)})`).join(", "))}.</p>` : ""}
        ${f.description ? `<p>${esc(f.description)}</p>` : ""}
        ${f.notes ? `<h3>How it works</h3><p>${esc(f.notes)}</p>` : ""}
        ${linkList(f.links)}
        <h3>Files</h3>${f.files.length ? `<ul class="code">${f.files.map(p => `<li>${esc(p)}</li>`).join("")}</ul>` : "<p>None recorded</p>"}
        ${f.symbols.length ? `<h3>Code symbols</h3><ul class="code">${f.symbols.map(s => `<li>${esc(s.name)}${s.location ? ` <span class="where">in ${esc(s.location)}</span>` : ""}</li>`).join("")}</ul>` : ""}
        <h3>Uses</h3>${list(f.uses, featureLink)}
        <h3>Used by</h3>${list(f.usedBy, featureLink)}
        <h3>Journeys</h3>${list(f.journeys, journeyLink)}`;
    } else if (kind === "j" && journeyById.has(id)) {
      const j = journeyById.get(id);
      const r = readiness(j);
      panel.innerHTML = `${close}<h2>${esc(j.name)}</h2><p class="pid">${esc(j.id)}</p>
        <p class="state" style="color:${r.ready ? "var(--built)" : "inherit"}">${esc(r.text)}</p>
        ${j.description ? `<p>${esc(j.description)}</p>` : ""}
        ${j.purpose ? `<h3>Why it exists</h3><p>${esc(j.purpose)}</p>` : ""}
        ${j.steps.length ? `<h3>How it goes</h3><ol>${j.steps.map(s => `<li>${esc(s)}</li>`).join("")}</ol>` : ""}
        ${linkList(j.links)}
        <h3>Features, in order</h3>${list(j.features, featureLink)}`;
    } else {
      panel.hidden = true;
      return;
    }
    panel.hidden = false;
  }

  function render() {
    renderSummary();
    document.querySelectorAll("[data-view]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.view === state.view)));
    document.querySelectorAll("[data-group]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.group === state.group)));
    document.getElementById("grouping").classList.toggle("hidden", state.view !== "features");
    document.getElementById("search").value = state.q;
    document.getElementById("archived").checked = state.archived;
    document.getElementById("lanes-button").classList.toggle("hidden", !lanes.length);
    document.getElementById("view").innerHTML =
      state.view === "journeys" ? renderJourneys() : state.view === "lanes" ? renderLanes() : renderFeatures();
    renderPanel();
    saveState();
  }

  function relate(id) {
    const view = document.getElementById("view");
    const f = byId.get(id);
    view.classList.toggle("relating", Boolean(f));
    view.querySelectorAll(".is-focus, .is-uses, .is-used-by").forEach(el => el.classList.remove("is-focus", "is-uses", "is-used-by"));
    if (!f) return;
    view.querySelectorAll("[data-feature]").forEach(el => {
      const other = el.dataset.feature;
      if (other === id) el.classList.add("is-focus");
      else if (f.uses.includes(other)) el.classList.add("is-uses");
      else if (f.usedBy.includes(other)) el.classList.add("is-used-by");
    });
  }

  document.addEventListener("click", e => {
    const t = e.target.closest("[data-view],[data-group],[data-feature],[data-journey],[data-close]");
    if (!t) return;
    if (t.dataset.view) state.view = t.dataset.view;
    else if (t.dataset.group) state.group = t.dataset.group;
    else if (t.dataset.feature) state.sel = "f:" + t.dataset.feature;
    else if (t.dataset.journey) state.sel = "j:" + t.dataset.journey;
    else if (t.hasAttribute("data-close")) state.sel = "";
    render();
  });
  const view = document.getElementById("view");
  view.addEventListener("mouseover", e => { const t = e.target.closest("[data-feature]"); relate(t ? t.dataset.feature : null); });
  view.addEventListener("mouseleave", () => relate(null));
  view.addEventListener("focusin", e => { const t = e.target.closest("[data-feature]"); relate(t ? t.dataset.feature : null); });
  view.addEventListener("focusout", () => relate(null));
  document.getElementById("search").addEventListener("input", e => { state.q = e.target.value.trim(); render(); document.getElementById("search").focus(); });
  document.getElementById("archived").addEventListener("change", e => { state.archived = e.target.checked; render(); });
  document.addEventListener("keydown", e => { if (e.key === "Escape" && state.sel) { state.sel = ""; render(); } });
  // The file is rewritten on every change to the map; reload when the tab is looked at again.
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") location.reload(); });

  render();
})();
</script>
</body>
</html>
"""
