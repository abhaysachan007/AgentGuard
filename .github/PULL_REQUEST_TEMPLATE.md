## What this PR does

<!-- One or two sentences. -->

## Why

<!-- Link the DECISIONS.md entry, issue, or threadlet that motivated it. -->

## Verification

- [ ] `pytest -v` → all pass
- [ ] `ruff check .` → clean
- [ ] `python tests/harness.py` → recall ≥ 1.0, false_block_rate ≤ 0.0
- [ ] If this adds a canonicalizer: harness case added in both
      `duplicate_cases` and `legitimate_cases`
- [ ] If this adds a store backend: all existing tests pass against it
- [ ] `CHANGELOG.md` entry under `[Unreleased]`

## Breaking changes

- [ ] None — or describe them here and justify in `DECISIONS.md`.
