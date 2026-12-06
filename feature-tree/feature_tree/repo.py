# feature_tree/repo.py
"""Where a project's map lives, and how paths are stored, across git worktrees.

Paths are the same in every worktree of a repository, so all worktrees share the
main checkout's map, and paths given inside any worktree are stored relative to
the project folder.
"""
from __future__ import annotations

import subprocess
import time
from functools import lru_cache
from pathlib import Path


def _git(path: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(path), *args], capture_output=True, text=True, timeout=5
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


@lru_cache(maxsize=64)
def _layout(project_dir: str) -> tuple[Path, Path | None, Path]:
    """(map root, main checkout, offset of the project folder inside its checkout)."""
    base = Path(project_dir).resolve()
    toplevel = _git(base, "rev-parse", "--show-toplevel")
    common = _git(base, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not toplevel or not common or Path(common).name != ".git":
        return base, None, Path(".")
    main = Path(common).parent.resolve()
    try:
        offset = base.relative_to(Path(toplevel).resolve())
    except ValueError:
        return base, None, Path(".")
    return main / offset, main, offset


def map_root(project_dir: str | Path) -> Path:
    """The folder whose .feat-tree holds this project's map.

    A project folder that already has a map keeps it. Otherwise a folder inside a
    git worktree uses the same folder in the main checkout.
    """
    base = Path(project_dir)
    if (base / ".feat-tree" / "features.db").exists():
        return base.resolve()
    return _layout(str(base))[0]


_worktrees: dict[str, tuple[float, list[tuple[Path, str]]]] = {}


def checkouts(project_dir: str | Path) -> list[tuple[Path, str]]:
    """(project folder, branch name) in every worktree of the repository."""
    root, main, offset = _layout(str(project_dir))
    if main is None:
        return [(root, "")]
    cached = _worktrees.get(str(main))
    if cached is None or time.time() - cached[0] > 30:
        listing = _git(main, "worktree", "list", "--porcelain") or ""
        found: list[tuple[Path, str]] = []
        for block in listing.split("\n\n"):
            lines = block.splitlines()
            path = next((l[len("worktree "):] for l in lines if l.startswith("worktree ")), None)
            branch = next((l[len("branch refs/heads/"):] for l in lines if l.startswith("branch refs/heads/")), "")
            if path:
                found.append((Path(path).resolve(), branch))
        cached = (time.time(), found or [(main, "")])
        _worktrees[str(main)] = cached
    return [(r / offset, branch) for r, branch in cached[1]]


def project_folders(project_dir: str | Path) -> list[Path]:
    """The project folder in every worktree of the repository, deepest first."""
    folders = {folder for folder, _ in checkouts(project_dir)} | {_layout(str(project_dir))[0]}
    return sorted(folders, key=lambda f: len(f.parts), reverse=True)


def project_relative(path: str, project_dir: str | Path) -> str:
    """Store a path relative to the project folder, whichever worktree it was given in.

    "src/a.ts", "/repo/src/a.ts", "/repo/.work/wt/lane/src/a.ts" and
    ".work/wt/lane/src/a.ts" all become "src/a.ts". Paths outside the project
    are kept as given.
    """
    text = path.strip()
    if not text:
        return text
    given = Path(text)
    candidate = given if given.is_absolute() else map_root(project_dir) / given
    resolved = candidate.resolve()
    for folder in project_folders(project_dir):
        try:
            return resolved.relative_to(folder).as_posix()
        except ValueError:
            continue
    return given.as_posix()
