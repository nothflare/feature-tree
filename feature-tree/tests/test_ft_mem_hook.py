# tests/test_ft_mem_hook.py
"""ft-mem's session-start hook loads the handoff note once and lists the other memories."""
import json
import subprocess
import sys
from pathlib import Path

HOOK = Path(__file__).parents[2] / "ft-mem" / "hooks" / "session-start.py"


def run_hook(cwd: Path) -> dict:
    result = subprocess.run(
        [sys.executable, str(HOOK)], input=json.dumps({"cwd": str(cwd)}),
        capture_output=True, text=True, check=True,
    )
    return json.loads(result.stdout)


def test_silent_without_memories(tmp_path):
    assert run_hook(tmp_path) == {}


def test_handoff_is_loaded_once_and_archived(tmp_path):
    memories = tmp_path / ".feat-tree" / "memories"
    memories.mkdir(parents=True)
    (memories / "handoff.md").write_text("Continue AUTH.session")
    (memories / "decisions.md").write_text("x")

    context = run_hook(tmp_path)["hookSpecificOutput"]["additionalContext"]
    assert "Continue AUTH.session" in context
    assert "Other memories: decisions" in context
    assert not (memories / "handoff.md").exists()
    archived = list((memories / "archive").glob("handoff-*.md"))
    assert len(archived) == 1 and archived[0].read_text() == "Continue AUTH.session"
    assert archived[0].name in context

    second = run_hook(tmp_path)["hookSpecificOutput"]["additionalContext"]
    assert "Continue AUTH.session" not in second
