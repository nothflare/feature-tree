# tests/test_hooks.py
"""Test hook functionality."""
import json
import os
import sqlite3
import tempfile
import sys
from pathlib import Path
from io import StringIO

# Add hooks directory to path for importing
sys.path.insert(0, str(Path(__file__).parent.parent / "hooks"))


def test_session_start_parse_restore_state():
    """SessionStart parses Restore State from handoff."""
    from session_start import parse_restore_state

    handoff_content = """# Handoff

## Completed
Did some work.

## Restore State
```json
{"feature": "AUTH.login", "being_modified": "refactoring"}
```

## Notes
Some notes.
"""

    result = parse_restore_state(handoff_content)
    assert result is not None
    assert result['feature'] == 'AUTH.login'
    assert result['being_modified'] == 'refactoring'


def test_session_start_no_restore_state():
    """SessionStart returns None when no Restore State."""
    from session_start import parse_restore_state

    handoff_content = """# Handoff

## Completed
Did some work.

## Notes
Some notes.
"""

    result = parse_restore_state(handoff_content)
    assert result is None


def test_session_start_malformed_json():
    """SessionStart handles malformed JSON gracefully."""
    from session_start import parse_restore_state

    handoff_content = """# Handoff

## Restore State
```json
{invalid json here}
```
"""

    result = parse_restore_state(handoff_content)
    assert result is None
