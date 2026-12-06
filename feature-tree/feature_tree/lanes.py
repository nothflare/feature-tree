# feature_tree/lanes.py
"""Which features each lane is changing, read from git. Agents write nothing for it.

A lane is a git worktree on its own branch. Its own changes are the files that
differ from where it branched off, committed or not. Where it branched off is
the branch git recorded when the lane's branch was created ("Created from notes"),
or else the main checkout's branch.

Standard library only, so the session-start hook can import it.
"""
from __future__ import annotations

import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from feature_tree import repo


@dataclass
class Lane:
    branch: str
    folder: str
    base: str
    commits: int
    started: float | None
    last_active: float | None
    last_subject: str
    files: list[str]
    features: list[str] = field(default_factory=list)
    unmapped: list[str] = field(default_factory=list)

    @property
    def active(self) -> bool:
        return bool(self.files)


def _git(cwd: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def _ok(cwd: Path, *args: str) -> bool:
    try:
        return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _branch_holding(main: Path, commit: str, branches: list[str], exclude: str,
                    empty: set[str]) -> str | None:
    """The branch a lane created from a bare commit most likely came from.

    Among the branches whose history contains the commit, prefer ones with work
    of their own over empty lanes, then the one with the fewest commits after it.
    """
    best = None
    for branch in branches:
        if branch == exclude or not _ok(main, "merge-base", "--is-ancestor", commit, branch):
            continue
        count = int((_git(main, "rev-list", "--count", f"{commit}..{branch}") or "0").strip() or 0)
        key = (branch in empty, count)
        if best is None or key < best[0]:
            best = (key, branch)
    return best[1] if best else None


def _created_from(main: Path, branch: str) -> str | None:
    out = _git(main, "reflog", "show", "--format=%gs", f"refs/heads/{branch}") or ""
    for line in reversed(out.splitlines()):
        if line.startswith("branch: Created from "):
            name = line[len("branch: Created from "):].strip()
            return None if name == "HEAD" else name
    return None


def _read_lane(folder: Path, branch: str, main: Path, main_branch: str) -> Lane | None:
    base = None
    merge_base = None
    for candidate in [_created_from(main, branch), main_branch]:
        if not candidate or candidate == branch:
            continue
        out = _git(folder, "merge-base", "HEAD", candidate)
        if out:
            base, merge_base = candidate, out.strip()
            break
    if merge_base is None:
        return None

    changed = set((_git(folder, "diff", "--name-only", "--relative", merge_base) or "").splitlines())
    untracked = set((_git(folder, "ls-files", "--others", "--exclude-standard") or "").splitlines())
    files = sorted(f for f in changed | untracked if f)

    log = [line.split("\t", 1) for line in (_git(folder, "log", "--format=%ct\t%s", f"{merge_base}..HEAD") or "").splitlines() if "\t" in line]
    times = [float(t) for t, _ in log]
    uncommitted = set((_git(folder, "diff", "--name-only", "--relative", "HEAD") or "").splitlines()) | untracked
    mtimes = []
    for f in uncommitted:
        try:
            mtimes.append(os.stat(folder / f).st_mtime)
        except OSError:
            pass
    stamps = times + mtimes
    return Lane(
        branch=branch,
        folder=str(folder),
        base=base,
        commits=len(log),
        started=min(stamps) if stamps else None,
        last_active=max(stamps) if stamps else None,
        last_subject=log[0][1] if log else ("uncommitted changes" if files else ""),
        files=files,
    )


def read_lanes(project_dir: str | Path) -> list[Lane]:
    """Every worktree other than the main checkout, with the files it changed."""
    root, main, _offset = repo._layout(str(project_dir))
    if main is None:
        return []
    main_branch = (_git(main, "rev-parse", "--abbrev-ref", "HEAD") or "").strip()
    others = [(f, b) for f, b in repo.checkouts(project_dir) if b and f.resolve() != root.resolve()]
    if not others:
        return []
    with ThreadPoolExecutor(max_workers=8) as pool:
        lanes = [lane for lane in pool.map(lambda fb: _read_lane(fb[0], fb[1], main, main_branch), others) if lane]
    branches = [b for _, b in others] + [main_branch]
    empty = {lane.branch for lane in lanes if not lane.active}
    for lane in lanes:
        if lane.base not in branches:
            lane.base = _branch_holding(main, lane.base, branches, lane.branch, empty) or lane.base
    return lanes


def attach_features(lanes: list[Lane], features: list[dict]) -> list[Lane]:
    """Match each lane's changed files to the features that record them."""
    owners: dict[str, set[str]] = {}
    for f in features:
        if f.get("status") == "archived":
            continue
        paths = set(json.loads(f.get("files") or "[]"))
        for sym in json.loads(f.get("code_symbols") or "[]"):
            if isinstance(sym, dict) and sym.get("location"):
                paths.add(sym["location"])
        for path in paths:
            owners.setdefault(path, set()).add(f["id"])
    for lane in lanes:
        touched: set[str] = set()
        lane.unmapped = []
        for path in lane.files:
            if path in owners:
                touched |= owners[path]
            else:
                lane.unmapped.append(path)
        lane.features = sorted(touched)
    return lanes


RECENT = 24 * 3600  # a lane with changes counts as in progress if active within this many seconds


def sort_out(lanes: list[Lane], now: float) -> tuple[list[Lane], list[Lane], list[Lane]]:
    """(in progress, parked, no changes). Parked lanes have changes but nothing recent."""
    in_progress = [l for l in lanes if l.active and l.last_active and now - l.last_active < RECENT]
    parked = [l for l in lanes if l.active and l not in in_progress]
    idle = [l for l in lanes if not l.active]
    return in_progress, parked, idle


def collisions(lanes: list[Lane]) -> dict[str, list[str]]:
    """Features changed in more than one of the given lanes, with those lanes.

    A lane and the branch it was created from (such as a track branch) are not
    parallel work, so that pair doesn't count.
    """
    touching: dict[str, list[Lane]] = {}
    for lane in lanes:
        for fid in lane.features:
            touching.setdefault(fid, []).append(lane)
    result = {}
    for fid, group in sorted(touching.items()):
        bases = {l.base for l in group}
        parallel = [l.branch for l in group if l.branch not in bases]
        if len(parallel) > 1:
            result[fid] = parallel
    return result


def _count(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def ago(seconds: float) -> str:
    if seconds < 90:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 48 * 3600:
        return f"{int(seconds // 3600)} h ago"
    return f"{int(seconds // 86400)} days ago"


def describe(lane: Lane, now: float) -> str:
    when = ago(now - lane.last_active) if lane.last_active else "no activity"
    commits = f"{lane.commits} commit{'' if lane.commits == 1 else 's'}"
    subject = f' ("{lane.last_subject}")' if lane.last_subject else ""
    return f"{lane.branch}, from {lane.base}: {commits}, last active {when}{subject}"


def board(lanes: list[Lane], now: float) -> str:
    """The text view of who is changing what, for agents."""
    if not lanes:
        return "No lanes: this repository has no other git worktrees."
    in_progress, parked, idle = sort_out(lanes, now)
    lines = []
    bases = {l.base for l in lanes}
    tracks = [l for l in in_progress + parked if l.branch in bases]
    in_progress = [l for l in in_progress if l not in tracks]
    parked = [l for l in parked if l not in tracks]
    for track in tracks:
        children = sum(1 for l in lanes if l.base == track.branch)
        lines.append(f"Track {describe(track, now)}. {_count(len(track.features), 'feature')} changed since "
                     f"{track.base}; {_count(children, 'lane')} created from it.")
    if in_progress:
        lines.append("Lanes in progress (changed in the last 24 hours):")
        for lane in in_progress:
            features = ", ".join(lane.features) if lane.features else "no features in the tree"
            extra = (f" {_count(len(lane.unmapped), 'changed file')} not in the tree." if lane.unmapped else "")
            lines.append(f"- {describe(lane, now)}. Changing {features}.{extra}")
        clashes = collisions(in_progress)
        if clashes:
            lines.append("Changed in more than one lane: " + "; ".join(
                f"{fid} ({', '.join(branches)})" for fid, branches in clashes.items()) + ".")
    else:
        lines.append("No lane has changed anything in the last 24 hours.")
    if parked:
        lines.append("Parked (changes not merged, nothing in the last 24 hours): " + ", ".join(
            f"{l.branch} ({_count(len(l.features), 'feature')}, {ago(now - l.last_active) if l.last_active else 'no activity'})"
            for l in parked) + ".")
    if idle:
        lines.append("No changes: " + ", ".join(l.branch for l in idle) + ".")
    return "\n".join(lines)


def changing(lanes: list[Lane], feature_id: str) -> list[Lane]:
    return [l for l in lanes if feature_id in l.features]
