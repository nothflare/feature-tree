# Feature Tree

The interface between human intent, AI agent, and code.

## Philosophy

### The Problem

AI agents are high-variance systems. They can reason, explore, and make decisions. But without context, they:
- Guess instead of knowing
- Duplicate instead of reusing
- Break things they didn't know existed
- Lose everything when sessions restart
- Degrade as context window fills up

Traditional solutions try to control agents with rigid rules. This doesn't work — you can't control a complex system with a simple one.

### The Solution

Feature Tree is a **semantic layer** that grows with your project. Not rules that constrain, but context that enables.

**Workflows** capture human intent — user journeys explained like you'd explain to a YC partner.

**Features** capture code reality — atomic units with technical notes for implementation.

**Semantic search** connects them — "auth" finds login, signin, credentials. Jump straight to context without guessing.

The agent starts at the right zoom level, with the right context in hand.

### Record What Has Converged

Projects are now built by many agents at once: designers prototyping three directions, builders in parallel git worktrees, reviewers, a manager holding it together. Feature Tree records only what has converged, so every one of them can find it without rediscovering the code:

- When a direction is chosen, it becomes a `planned` feature or workflow, described by that direction.
- When an implementation run is done and its checks pass, the agent records the files, symbols and dependencies, and the entry becomes `active`.
- Prototypes, design alternatives and work in progress are not recorded. That search changes too fast; it lives in the conversation and the briefs.

[docs/logging-scope.md](docs/logging-scope.md) spells this out with a worked example of one round of parallel work.

Many agents can write at once. All worktrees of a repository share the main checkout's map, list fields can be added to without overwriting each other, and `index` writes a whole batch in one call. Each entry says when it may no longer match the code, and when its code is only on another branch. Entries link to the chosen prototype, the build plan and pictures of the result.

Who is working on what is read from git, not recorded: for each worktree, Feature Tree matches the files changed since it branched off to features, and shows the lane's latest commit and features changed in more than one lane.

## How It Works

### Workflow-First Approach

```
Task arrives
    ↓
search_workflows("what user wants")  ← Start here (broad context)
    ↓
get_workflow(id) → steps, dependencies, purpose
    ↓
get_feature(id) → files, symbols, technical notes (focused context)
    ↓
Read actual code (only when needed)
```

One workflow often contains all context needed for a task. No need to grep the entire codebase.

### Two Trees, Connected

| Tree | What It Captures | Audience |
|------|------------------|----------|
| **Workflows** | User journeys, steps, why it exists | Human (YC partner level) |
| **Features** | Atomic code units, how it works | Developer (implementation level) |

The link is the power:
- `get_feature("AUTH.login")` → shows which workflows use it
- `get_workflow("USER.login_flow")` → shows which features are done vs planned

### Field Definitions

**Workflows:**
- `description` — Explain to a YC partner (what the journey IS)
- `purpose` — Technical goal (why it exists in the system)
- `steps` — Actual flow in plain language

**Features:**
- `description` — Explain to a YC partner (what it does, user-facing)
- `technical_notes` — Explain to a developer (how it works, gotchas)

Both self-contained. Enough detail that Claude can understand without asking questions.

### Semantic Search

Search finds related concepts, not just keywords.

```
search_features("auth")     → finds: login, signin, credentials, session
search_workflows("payment") → finds: checkout, subscription, refund
```

Jump straight to the right context. Prevents duplicates, prevents hallucination, prevents blind spots.

## Installation

```bash
/plugin marketplace add github:Nothflare/feature-tree
/plugin install feature-tree@feature-tree
/plugin install ft-mem@feature-tree
# Restart Claude Code
```

The plugins install for all your projects. In a project without a feature tree, the session-start hooks add nothing and the tools create nothing; they say the project has no feature tree and point to `/feature-tree:bootstrap` (existing code) or `/feature-tree:brainstorm` (new project). The feature tree is created the first time a feature or workflow is added.

### Semantic Search Setup (Optional)

Without an API key, search falls back to keyword matching. Search results say so in their first line, and also when semantic search fails (for example, a rejected key) or the index is still being built.

Set an OpenRouter key in the plugin's settings. Claude Code keeps it in secure storage:

```
/plugin configure feature-tree@feature-tree
```

Then run `/reload-plugins` or restart Claude Code. Entries that were added before the key was set are embedded in the background.

Each embedding model gets its own index. If you change `FT_EMBEDDING_MODEL`, the old index is deleted and every entry is embedded again with the new model.

You can also set the key and the other options as environment variables, for example in the `env` block of `~/.claude/settings.json`. `FT_EMBEDDING_API_KEY` takes precedence over the plugin setting.

| Env Variable | Default | Description |
|--------------|---------|-------------|
| `FT_EMBEDDING_API_KEY` | (plugin setting) | OpenRouter API key |
| `FT_EMBEDDING_MODEL` | `mongodb/voyage-4-large` | Model (any OpenRouter embedding model) |
| `FT_EMBEDDING_ENDPOINT` | `https://openrouter.ai/api/v1/embeddings` | Endpoint |

## MCP Tools

### Search (use BEFORE implementing)

| Tool | Purpose |
|------|---------|
| `search_features(query)` | Find existing features, prevent duplicates |
| `search_workflows(query)` | Find user journeys, understand broad context |

### Get (use AFTER search for full context)

| Tool | Purpose |
|------|---------|
| `get_feature(id)` | Files, symbols, dependencies, what depends on this |
| `get_workflow(id)` | Steps, purpose, which features are ready vs blocked |
| `map()` | Rewrite the visual map and return its path |
| `lanes()` | Which features each git worktree is changing, read from git |

### Create/Update

| Tool | Purpose |
|------|---------|
| `add_feature(...)` | Create a feature: `planned` when a design is approved, or after building something new |
| `update_feature(...)` | Update files, symbols, notes after implementing; `checked=True` confirms it still matches the code |
| `index(features, workflows, file)` | Create or update many entries in one call; `file` reads a large batch from JSON |
| `add_workflow(...)` | Create a workflow, after the features it depends on |
| `update_workflow(...)` | Update steps, dependencies |
| `delete_feature(id)` | Archive (active) or delete (planned) |
| `delete_workflow(id)` | Archive (active) or delete (planned) |

A list field passed directly replaces the whole list. To add or remove items without replacing the rest, use `add` and `remove`, for example `update_feature(id, add={"files": ["src/auth/totp.ts"]})`. These are safe when several agents update the same entry at once.

### Visual map

Every change rewrites `.feat-tree/map.html`, a single page you open from Finder; it reloads itself when you come back to its tab. Journeys are drawn as transit lines through their features: filled stations are built, rings are planned, pills are on several journeys, an amber halo marks an entry that may be stale, and a dashed stretch is not built yet. A second view groups features by category or journey, a Lanes view shows which features each worktree is changing, and clicking anything shows the full entry, with linked pictures as thumbnails.

### Freshness

Each feature remembers the git commit at which its files or symbols were last written. `get_feature`, search results, the map and the session summary flag files that no longer exist, symbols whose name no longer appears in their file, and files changed since that commit, including changes merged from other branches. Code that exists only in another worktree is reported as not in this checkout yet, with the branch, rather than as stale.

## Usage

### Simple Rule

- **Search before implementing**
- **When a direction is chosen, add it as planned features, then the workflows that use them**
- **When an implementation run is done, record its files and symbols and mark it active**
- **Don't record prototypes or alternatives**

### Status

Status tells you what you CAN DO with something:

| Status | Meaning | Action |
|--------|---------|--------|
| `planned` | Designed, not in code | Don't depend on it yet |
| `active` | Implemented, working | Safe to use |
| `archived` | Deprecated/removed | Update things depending on it |

### being_modified

Marks unfinished work, so the next session or agent knows to continue it. The session-start hook lists these features. Set it back to `none` when the work is done.

| Value | When |
|-------|------|
| `building` | First-time implementation, incomplete |
| `refactoring` | Changing approach, incomplete |
| `fixing` | Bug fix, incomplete |
| `extending` | Adding features, incomplete |

## Skills

| Skill | Purpose |
|-------|---------|
| `/feature-tree:brainstorm` | Design through Discovery → Product → Design → Specification |
| `/feature-tree:executing-plans` | Execute plans with commits between tasks |
| `/feature-tree:commit` | Commit with feature tree update |
| `/feature-tree:bootstrap` | Discover features from existing codebase |
| `/ft-mem:handoff` | Save context before /clear |
| `/ft-mem:brainstorm-sync` | Sync brainstorm discoveries to memory |

## Storage

```
.feat-tree/
├── features.db      # SQLite: entries, keyword index (FTS5) and vectors for semantic search
├── map.html         # Visual map, rewritten on every change
├── FEATURES.md      # Auto-generated
├── WORKFLOWS.md     # Auto-generated
├── CONTEXT.md       # Product context
├── memories/        # Cross-session context
│   ├── handoff.md   # Loaded once by the next session, then moved to archive/
│   ├── archive/
│   ├── user.md
│   ├── scope.md
│   └── decisions.md
```

## Requirements

- Python 3.11+
- uv

## License

MIT
