# ROLLBACK

Safe revert recipes. Run before a risky AI refactor.

## Before any large change

```bash
git status                              # must be clean
git stash push -u -m "pre-change snapshot"
git log --oneline -5 > .rollback-log    # mark where we are
```

## Revert the latest commit

```bash
git log --oneline -3
git revert HEAD                         # creates a revert commit, non-destructive
```

## Revert a file to the last commit

```bash
git checkout HEAD -- path/to/file.py
```

## Revert the whole working tree (nuclear)

```bash
git status                              # LOOK first
git stash push -u -m "trashing this"    # keep anyway
git reset --hard HEAD
```

## Revert the engine but keep new tests

```bash
git checkout HEAD -- agentguard/
# tests under tests/ are kept
pytest -v                               # expect new tests to fail against old engine
```

## Un-break the 48h demo if it starts failing

```bash
git log --follow tests/test_48h_demo.py # when did it last pass?
git log --oneline agentguard/           # engine commits since then
git diff HEAD~N agentguard/             # what changed
# revert the specific engine commit
git revert <sha>
```

## Backup the SQLite dedup store before migration

```bash
cp agentguard.db agentguard.db.bak
```

## Restore the stash

```bash
git stash list
git stash pop stash@{0}                 # or apply, if you want to keep the stash
```

## Never run these without explicit user ask

- `git push --force`
- `git branch -D main`
- `rm -rf .git`
- `git reset --hard origin/main` (silently drops all local commits)

## Sanity after rollback

```bash
pytest -v                               # 22 green or investigate
python tests/harness.py                 # recall 1.0, false_block 0.0
```
