# CHECKLIST

Hard verification steps. Run these before approving any AI diff.

## Every change

- [ ] `pytest -v` → all pass
- [ ] `ruff check .` → clean
- [ ] `python tests/harness.py` → recall 1.0, false_block_rate 0.0
- [ ] Diff touches no file in `CONSTRAINTS.md` without a `DECISIONS.md` entry

## Adding a canonicalizer

- [ ] `register_canonicalizer("<action>", _<action>_canonicalizer)` at module scope in `canonicalizers.py`
- [ ] Test: two differently-serialized inputs → same fingerprint
- [ ] Test: two semantically-different inputs → different fingerprint
- [ ] Harness: new case in `duplicate_cases` AND `legitimate_cases`
- [ ] README: action type added to the list

## Adding a store backend

- [ ] Implements `try_claim`, `mark_succeeded`, `mark_failed`, `get`
- [ ] `try_claim` is atomic (document the primitive used: INSERT OR, SET NX, CAS)
- [ ] All existing tests pass with the new backend substituted
- [ ] Concurrency test shows 1-of-N-threads semantics
- [ ] Store-failure test shows fail-safe behavior
- [ ] Extras in `pyproject.toml`: `[project.optional-dependencies].<name>`

## Adding a framework adapter

- [ ] File in `agentguard/adapters/<name>.py` — no engine edits
- [ ] Zero imports of engine internals beyond `Guard`
- [ ] Example in `examples/<name>_guarded.py` — runs without the framework installed
- [ ] Contract test in `tests/test_adapters.py`
- [ ] README: adapter listed

## Shipping a release

- [ ] Version bump in `pyproject.toml`
- [ ] `CHANGELOG.md` entry
- [ ] All CI matrix (3.10/3.11/3.12) green
- [ ] `python -m build` succeeds
- [ ] Tag `v<version>` and push

## Before saying "it works"

- [ ] Ran `examples/two_agents_one_booking.py` and saw "1 bookings, $500 charged"
- [ ] Ran `pytest tests/test_48h_demo.py -v` and saw 3/3 pass
- [ ] Did NOT confuse "tests pass" with "feature works" — for UI/proxy, actually curled it
