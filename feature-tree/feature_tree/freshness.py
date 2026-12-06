# feature_tree/freshness.py
"""Whether a feature's recorded files and symbols still match the code.

Standard library only, so the session-start hook can import it with the
system Python.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

LOG_LIMIT = 5000  # commits of first-parent history read in one pass


def _git(cwd: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def head_commit(folder: Path) -> str | None:
    out = _git(folder, "rev-parse", "HEAD")
    return out.strip() if out else None


def symbol_base(name: str) -> str:
    """The part of a symbol name to look for in its file: "Library.add(id:)" -> "add"."""
    name = name.split("(")[0].split("<")[0]
    for sep in ("::", ".", "#", "/"):
        name = name.split(sep)[-1]
    return name.strip()


class Checker:
    """Checks features against one checkout, reading each file and the git history once per batch."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self._others: list[tuple[Path, str]] | None = None
        self._texts: dict[str, str | None] = {}
        self._changed: dict[str, set[str] | None] = {}
        self._log: list[tuple[str, list[str]]] | None = None
        self._dirty: set[str] = set()

    def _text(self, rel: str) -> str | None:
        if rel not in self._texts:
            try:
                self._texts[rel] = (self.folder / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                self._texts[rel] = None
        return self._texts[rel]

    def _other_checkouts(self) -> list[tuple[Path, str]]:
        """The same project folder in the repository's other worktrees, with their branches."""
        if self._others is None:
            try:
                from feature_tree.repo import checkouts
                me = self.folder.resolve()
                self._others = [(f, b) for f, b in checkouts(self.folder) if f.resolve() != me]
            except Exception:
                self._others = []
        return self._others

    def _branches_with(self, rel: str, base: str | None = None) -> list[str]:
        """Branches of other worktrees whose copy of rel exists (and contains base, if given)."""
        branches = []
        for folder, branch in self._other_checkouts():
            path = folder / rel
            if not path.exists():
                continue
            if base:
                try:
                    if base not in path.read_text(encoding="utf-8", errors="replace"):
                        continue
                except OSError:
                    continue
            branches.append(branch or folder.name)
        return sorted(set(branches), key=lambda b: (len(b), b))

    def _load_history(self):
        if self._log is not None:
            return
        out = _git(self.folder, "log", f"-n{LOG_LIMIT}", "--first-parent", "--diff-merges=first-parent",
                   "--format=%x00%H", "--name-only", "--relative", "HEAD") or ""
        self._log = []
        for chunk in out.split("\x00")[1:]:
            lines = [line for line in chunk.splitlines() if line.strip()]
            if lines:
                self._log.append((lines[0], lines[1:]))
        dirty = _git(self.folder, "diff", "--name-only", "--relative", "HEAD") or ""
        self._dirty = set(dirty.splitlines())

    def changed_since(self, commit: str) -> set[str] | None:
        """Files changed after commit, including merges and uncommitted edits. None if unknown."""
        if commit in self._changed:
            return self._changed[commit]
        self._load_history()
        changed = set(self._dirty)
        result = None
        for sha, files in self._log or []:
            if sha.startswith(commit) or commit.startswith(sha):
                result = changed
                break
            changed |= set(files)
        if result is None:
            # Not on this branch's first-parent history, for example written in a lane.
            out = _git(self.folder, "diff", "--name-only", "--relative", commit)
            result = set(out.splitlines()) if out is not None else None
        self._changed[commit] = result
        return result

    def problems(self, feature: dict) -> list[str]:
        """Plain reasons the entry may be stale; empty when it matches the code."""
        return self.check(feature)[0]

    def check(self, feature: dict) -> tuple[list[str], list[str]]:
        """(reasons the entry may be stale, notes about code found only on other branches)."""
        problems, notes, _ = self.check_detail(feature)
        return problems, notes

    def check_detail(self, feature: dict) -> tuple[list[str], list[str], list[str]]:
        """(stale reasons, notes about code only on other branches, those branches, shortest first).

        A file or symbol missing here but present in another worktree is not stale:
        it hasn't been merged into this branch yet, so it is reported separately.
        """
        files = json.loads(feature.get("files") or "[]")
        symbols = json.loads(feature.get("code_symbols") or "[]")
        problems: list[str] = []
        elsewhere: dict[str, list[str]] = {}

        missing = []
        for f in files:
            if (self.folder / f).exists():
                continue
            branches = self._branches_with(f)
            if branches:
                elsewhere[f] = branches
            else:
                missing.append(f)
        if missing:
            problems.append("missing " + ", ".join(missing))

        not_found = []
        for sym in symbols:
            if not isinstance(sym, dict) or not sym.get("location"):
                continue
            loc = sym["location"]
            if loc in missing or loc in elsewhere:
                continue
            text = self._text(loc)
            base = symbol_base(sym.get("name", ""))
            if text is not None and (not base or base in text):
                continue
            branches = self._branches_with(loc, base or None)
            if branches:
                elsewhere[f"{sym.get('name')} in {loc}"] = branches
            elif text is None:
                if loc not in files:
                    not_found.append(f"{sym.get('name')} ({loc} is missing)")
            else:
                not_found.append(f"{sym.get('name')} in {loc}")
        if not_found:
            problems.append("symbol not found: " + ", ".join(not_found))

        commit = feature.get("written_commit")
        if commit:
            changed = self.changed_since(commit)
            touched = [f for f in files if changed and f in changed and f not in missing and f not in elsewhere]
            if touched:
                problems.append(f"changed since {commit[:7]}: " + ", ".join(touched))

        notes = []
        branches: list[str] = []
        if elsewhere:
            branches = sorted({b for bs in elsewhere.values() for b in bs}, key=lambda b: (len(b), b))
            shown = ", ".join(branches[:3]) + (f" and {len(branches) - 3} more" if len(branches) > 3 else "")
            notes.append(f"only on other branches ({shown}): " + ", ".join(elsewhere))
        return problems, notes, branches
