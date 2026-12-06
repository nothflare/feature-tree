# tests/test_hook_wrappers.py
"""Claude Code runs the hook wrappers directly, so on macOS and Linux they must be executable."""
import subprocess
from pathlib import Path

REPO = Path(__file__).parents[2]
WRAPPERS = ["feature-tree/hooks/run-python-hook.cmd", "ft-mem/hooks/run-python-hook.cmd"]


def test_wrappers_are_executable_in_git():
    out = subprocess.run(["git", "ls-files", "-s", *WRAPPERS], cwd=REPO,
                         capture_output=True, text=True, check=True).stdout
    modes = {line.split()[3]: line.split()[0] for line in out.splitlines()}
    assert modes == {w: "100755" for w in WRAPPERS}
