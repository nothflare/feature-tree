# Feature Tree v5: one map for many agents

Design written 2026-12-05, after discussion with the owner. Source for how projects are built now: `reality.management/.work/for-feature-tree/how-this-project-is-developed.md`, plus the pilot map in reality.management (92 features written in about six minutes on 2026-12-05, all embedded, no workflows).

## How projects are built now

One owner works with a manager session and many agents at once. In reality.management, one manager ran 52 workflows with about 200 agents in 27 hours, across 14 git worktrees and 44 browser prototypes, while a second manager worked on another track. A piece of the product goes through rounds: browser prototypes (often three competing designs), the owner's choice, an implementation run in the real app in one or more lanes, review and mending.

## What Feature Tree records

Feature Tree records what has converged, and nothing that is still being searched for.

- Prototyping is a search: designs are added and cut quickly, and logging them would only slow the search down. Prototypes and their details stay in the manager's context and the briefs.
- A direction that has been chosen has converged. It becomes a `planned` feature (or workflow), described by that direction.
- An implementation run is where the design meets the real app and the code converges. When the run's code is done and its checks pass, the agent records the files, symbols and dependencies, and the feature becomes `active`.

So the model stays as it is: features are atomic capabilities pointing to code, workflows are the user-facing groupings of features, and status (`planned`, `active`, `archived`) says what you can do with an entry. v5 adds what lets many agents in many worktrees share one map.

## Changes

1. **Safe concurrent writes.** SQLite runs in WAL mode with a busy timeout, so several sessions can write to one map. `update_feature` and `update_workflow` take `add` and `remove` for list fields, applied in one transaction, so two agents adding files at the same time don't overwrite each other.
2. **Vectors in SQLite, no ChromaDB.** ChromaDB's local storage has no locking between processes, according to several reports, and two sessions in one project are two processes. Vectors move into a table in the same SQLite file, with the model and a hash of the embedded text. A project has hundreds of entries, so comparing a query with all of them in numpy takes milliseconds. This removes 84 of the 102 installed packages.
3. **One map for every worktree.** A session started inside a git worktree uses the main checkout's map, found through `git rev-parse --git-common-dir`. Paths given under any worktree (for example `.work/wt/notes-map6/Core/...`) are stored relative to the repository, since paths are the same in every worktree.
4. **Bulk indexing.** An `index` tool creates or updates a list of features and workflows in one call and one transaction, and reports what it created, updated and warned about. Bootstrapping or recording an implementation run takes a few calls instead of one per entry.
5. **Freshness.** Each entry remembers the git commit at which it was last written. `get_feature`, search results and the session summary flag entries whose files no longer exist, whose symbols are no longer found in their files, or whose files changed in git since the entry was written, which covers changes that came in through merges.
6. **The visual map.** `.feat-tree/map.html` is regenerated on every write. It is one self-contained file with no server, opened from Finder. Features are grouped by workflow and by ID prefix, coloured by status, with stale entries marked, dependencies highlighted on hover, and a detail panel with the full entry. A `map` tool regenerates it and returns its path.
7. **Instructions.** The server instructions and skills say when to write: when a direction is chosen, and when an implementation run is done. They say not to record prototypes.

## Added after review

The reality.management manager's note asked for a view of who is working on what in each lane, and for links from features to their prototype folders, plans and pictures. The owner agreed with both:

- **Links.** Features and workflows link to the chosen prototype (recorded with the direction) and to the build plan and pictures of the result (recorded with the run). These are pointers to converged choices; alternatives are still not recorded.
- **Lanes, read from git.** Nothing is recorded. For each worktree, Feature Tree takes the files changed since it branched off (from the branch git recorded at creation), matches them to features, and shows the lane's latest commit and last activity. The `lanes` tool, `get_feature`, search, the session summary and the map's Lanes view show it, with features changed in more than one lane flagged.

## Not included

- No states or records for prototyping, variants or progress. Those change too fast and belong in context.
- No free tags or facets. Workflows are the user-facing grouping.

## Build order

One commit each, with tests: the changes above in order 1 to 7, then the README and version 5.0.0.
