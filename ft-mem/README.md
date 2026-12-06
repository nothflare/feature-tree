# ft-mem

Session continuity for Claude Code. Companion plugin to feature-tree.

## Why Use ft-mem?

### The Problem

Without session memory:
- Every `/clear` loses all context
- Next Claude re-asks the same questions
- Debugging progress lost
- Design decisions forgotten

### What ft-mem Gives You

| Before | After |
|--------|-------|
| "What were we working on?" → no idea | Next session reads handoff.md automatically |
| "Why did we choose X?" → lost forever | Decision recorded in memories/architecture.md |
| "What files are involved?" → grep again | Handoff lists files, features, and state |

## Installation

```bash
/plugin marketplace add github:Nothflare/feature-tree
/plugin install ft-mem@feature-tree
# Restart Claude Code
```

Usually installed alongside feature-tree.

## Skills

### /ft-mem:handoff

**Use before `/clear`** to save session context.

```
Human: /ft-mem:handoff

Claude: [Creates handoff.md with current state]
        - What we were working on
        - Features created/modified
        - Key decisions and why
        - What to do next

        Safe to /clear.
```

The next session reads handoff.md once and continues. The hook then moves the note to `memories/archive/`, so later sessions don't load an old handoff.

### /ft-mem:brainstorm-sync

**After brainstorming sessions.** Syncs discoveries to project memory:
- Updates CONTEXT.md with new insights
- Creates relevant memory files

## How It Works

### Session Start

The ft-mem hook injects `.feat-tree/memories/handoff.md`, if it exists, then moves it to `memories/archive/` with a timestamp. It also lists the other memory files so Claude can read them when needed. feature-tree's own hook injects `.feat-tree/CONTEXT.md` and a summary of the feature tree.

### Before /clear

Run `/ft-mem:handoff`. It writes `handoff.md` with:
1. A pointer to the plan, instead of a copy of it
2. Progress: which features are done, current and planned
3. Where the current task stopped and what comes next
4. Decisions made and approaches that failed, each with the reason

### Next Session

Claude automatically:
1. Reads handoff context
2. Queries Feature Tree for mentioned features
3. Continues where you left off

## Storage

```
.feat-tree/
├── CONTEXT.md              # Product context (injected by feature-tree at session start)
└── memories/
    ├── handoff.md          # Session handoff (read once on startup, then archived)
    ├── archive/            # Handoffs that have been read
    ├── codebase_structure.md
    ├── code_style.md
    ├── debugging_*.md
    └── [anything].md       # You can create any memory files
```

## Memory Files

Create any `.md` file in `memories/` for persistent knowledge:

| File | Purpose |
|------|---------|
| `code_style.md` | Project conventions |
| `codebase_structure.md` | Key directories and patterns |
| `api_patterns.md` | API conventions |
| `debugging_auth.md` | Solved auth issues |

These survive `/clear` and provide context to future sessions.

## Benefits

1. **No re-explaining**: Context persists across sessions
2. **No repeated mistakes**: Debugging notes prevent re-trying failed approaches
3. **Seamless handoff**: Start where you left off
4. **Team knowledge**: Memory files work for any Claude session on the project

## License

MIT
