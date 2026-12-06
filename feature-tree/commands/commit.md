---
description: "Commit and record the commit, files and symbols in Feature Tree. Only in projects with a feature tree."
---

1. Stage and commit current changes with a descriptive message. Don't push.
2. Record in Feature Tree, with update_feature() for one feature or index() for several:
   - The commit hash(es) for the feature you worked on
   - Any new code_symbols discovered
   - Any new files touched
   - Update status if appropriate (e.g., planned → active)
3. If this was a new feature, use add_feature() first
