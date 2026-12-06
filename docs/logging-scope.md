# Feature Tree logging scope

Feature Tree records what has converged. The search that leads there stays in the conversation and the briefs.

A feature tree is read by agents who start cold: planners, builders, reviewers and the next session. It saves them from rediscovering the code, but only if every entry is true and lasting. Anything that changes faster than an agent can use it is noise, and logging it slows down the agents doing the search.

## Write at two moments

1. When a direction is chosen, add it as a `planned` feature or workflow. Describe the direction in plain words: what it does and what the user sees. Link the chosen prototype with `links`, so builders can find the design they implement. Leave out how the prototype was built.
2. When an implementation run is done and its checks pass, record the files, code symbols and dependencies, and set the status to `active`. Link the build plan and pictures of the result.

After that, update an entry only when converged code changes it: a mending pass, a refactor, or a removal, which archives it.

## Don't write

- Prototypes' files or technical details (link the chosen prototype instead)
- Design alternatives that weren't chosen
- Who is working on what, lanes, rounds or progress. Feature Tree reads this from git: `lanes` and the map's Lanes view show which features each worktree is changing
- The contents of plans, reviews, findings and research (link the plan instead)
- Decisions and their reasons, which belong in the project's own notes (in reality.management, `.work/DECISIONS.md`)

## Example: one round in reality.management

| Step | Feature Tree |
|---|---|
| The owner describes what they want | Nothing |
| Three designers each make a browser prototype | Nothing |
| The owner reacts, and there are more rounds of stills | Nothing |
| The owner chooses a direction | The manager adds it: planned features and the workflow, in one `index` call, linked to the chosen prototype |
| A planner writes a build plan | Nothing is written. The planner searches the tree, reads entries before reading code, and checks `lanes` for other lanes changing the same features |
| Builders implement in parallel lanes (notes-map6, notes-sheet6) | Nothing while they work; `lanes` shows from git which features each lane is changing. When a run is done and its checks pass, its builder records files, symbols, uses and status `active`, and links the plan and pictures of the result |
| A reviewer reports faults and a mending pass fixes them | The mending builder updates the entries if files or symbols changed. The review isn't recorded |
| A lane is dropped | Nothing, if it never finished. If it had recorded entries, correct or archive them |
| The owner tries the build and wants it redone | Nothing until the next direction is chosen and the next run is done. Then update the entries |

## Who writes

- The manager records chosen directions.
- Builders record their own finished runs, because they know the files and symbols.
- Everyone else only reads.

## How to write

- Write several entries with `index`, not one call each. For a large batch, write it to a JSON file and pass `file=`.
- Add to lists with `add` and `remove`. Several agents can do this at the same time.
- Write descriptions for someone who wasn't in the session, and technical notes for a developer.
- When an entry is marked as possibly stale, check the code, fix the entry, and confirm it with `checked=True`. Confirm many at once with `index` entries such as `{"id": "AUTH.login", "checked": true}`.

## A quick test

Before writing, ask two questions: will this still be true next week, and does a builder starting cold need it? If either answer is no, leave it out.
