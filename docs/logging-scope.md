# Feature Tree logging scope

Feature Tree records what has converged. The search that leads there stays in the conversation and the briefs.

A feature tree is read by agents who start cold: planners, builders, reviewers and the next session. It saves them from rediscovering the code, but only if every entry is true and lasting. Anything that changes faster than an agent can use it is noise, and logging it slows down the agents doing the search.

## Write at two moments

1. When a direction is chosen, add it as a `planned` feature or workflow. Describe the direction in plain words: what it does and what the user sees. Leave out how the prototype was built.
2. When an implementation run is done and its checks pass, record the files, code symbols and dependencies, and set the status to `active`.

After that, update an entry only when converged code changes it: a mending pass, a refactor, or a removal, which archives it.

## Don't write

- Prototypes, their files or their technical details
- Design alternatives that weren't chosen
- Who is working on what, lanes, rounds or progress
- Plans, reviews, findings and research
- Decisions and their reasons, which belong in the project's own notes (in reality.management, `.work/DECISIONS.md`)

## Example: one round in reality.management

| Step | Feature Tree |
|---|---|
| The owner describes what they want | Nothing |
| Three designers each make a browser prototype | Nothing |
| The owner reacts, and there are more rounds of stills | Nothing |
| The owner chooses a direction | The manager adds it: planned features and the workflow, in one `index` call |
| A planner writes a build plan | Nothing is written. The planner searches the tree and reads entries before reading code |
| Builders implement in parallel lanes (notes-map6, notes-sheet6) | Each builder records its features when its run is done and its checks pass: files, symbols, uses, status `active` |
| A reviewer reports faults and a mending pass fixes them | The mending builder updates the entries if files or symbols changed. The review isn't recorded |
| A lane is dropped | Nothing, if it never finished. If it had recorded entries, correct or archive them |
| The owner tries the build and wants it redone | Nothing until the next direction is chosen and the next run is done. Then update the entries |

## Who writes

- The manager records chosen directions.
- Builders record their own finished runs, because they know the files and symbols.
- Everyone else only reads.

## How to write

- Write several entries with `index`, not one call each.
- Add to lists with `add` and `remove`. Several agents can do this at the same time.
- Write descriptions for someone who wasn't in the session, and technical notes for a developer.
- When an entry is marked as possibly stale, check the code, fix the entry, and confirm it with `checked=True`.

## A quick test

Before writing, ask two questions: will this still be true next week, and does a builder starting cold need it? If either answer is no, leave it out.
