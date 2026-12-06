# Portfolio Manager local-storage migration

The niche ignore rule protects new, untracked files. Existing tracked files must not be removed until a verified local backup exists: a Git pull that deletes tracked files can remove the owner's local copies. Do not use git clean, git reset --hard, or git rm on the local work tree.

Before the final untracking commit, close Portfolio Manager and all project workers and run from the repository root:

```powershell
python -m business_portfolio.tools.local_niches backup
```

Keep the printed verified backup path outside the repository. After a separately reviewed untracking update, restore before launching the manager:

```powershell
python -m business_portfolio.tools.local_niches restore --destination "PATH_TO_VERIFIED_BACKUP"
```

Restore refuses to overwrite changed files. Fresh installations seed the 24 default niche definitions; existing and intentionally deleted niches are not recreated. Historical Git commits are not rewritten. The generated index/browser and other currently tracked derived data must also be reviewed before final untracking.

Canonical deliverables belong in the record's work folder. Private franchise and worker staging data remain in the private controller storage for isolation; staging is not a second canonical workspace.
