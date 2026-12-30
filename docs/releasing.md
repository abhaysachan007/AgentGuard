# Releasing

Instructions for a human cutting an AgentGuard release. Every step below is
something a person runs or configures; nothing here is automated yet.

!!! note "No release automation exists yet"
    There is no release workflow, no PyPI project, no trusted publisher, and no
    npm package. `.github/workflows/ci.yml` is the only workflow, and it runs
    three jobs on push and pull request:

    | Job | What it runs |
    |---|---|
    | `test` | `pytest -v` and `ruff check .` on Python 3.10, 3.11 and 3.12 |
    | `chaos` | `pytest tests/test_chaos.py -v` against a real Postgres 16 and Redis 7 service container |
    | `node` | `npm test` in `packages/agentguard-js`, then `pytest tests/test_cross_language_keys.py -v` |

    Note what CI does **not** run: `mypy`, `tests/harness.py`, and
    `scripts/check_api_surface.py`. Until they are added as jobs, the
    pre-release checklist below is the only thing enforcing them.

    Treat this page as the procedure to *set up and then follow*, not a
    description of a pipeline already running.

## One-time setup

### 1. Register the PyPI project and a trusted publisher

[Trusted publishing](https://docs.pypi.org/trusted-publishers/) lets a GitHub
Actions workflow authenticate to PyPI over OIDC, so there is no long-lived API
token to leak, store, or rotate. Configure it before the first upload, using
PyPI's "pending publisher" flow for a project that does not exist yet.

On PyPI, under the project's publishing settings, register:

| Field | Value |
|---|---|
| Owner | `abhaysachan007` |
| Repository | `agentguard` |
| Workflow filename | `release.yml` |
| Environment name | `pypi` |

Then create a GitHub environment named `pypi` with a required reviewer. The
environment is optional as far as PyPI is concerned and strongly recommended
anyway: it is what forces a second pair of eyes between a tag being pushed and
an artifact reaching the index.

### 2. Decide on signing

Two mechanisms, and they answer different questions. Set up both.

| Mechanism | Answers | Where the proof lives |
|---|---|---|
| **PyPI attestations** | "Was this file uploaded by the workflow the maintainer declared?" | On PyPI, next to the file |
| **Cosign / Sigstore `sign-blob`** | "Is this file I downloaded from anywhere the one the release workflow produced?" | A `.sigstore.json` bundle attached to the GitHub release |
| **GitHub artifact attestations** | "What source and workflow built this?" | GitHub, verifiable with `gh attestation verify` |

PyPI attestations come for free: `pypa/gh-action-pypi-publish` generates and
uploads them by default when publishing with a trusted publisher, with no extra
configuration. You get them by using the action, not by adding steps.

All three are keyless. There is no private key to generate, guard, or lose —
identity comes from the workflow's OIDC token, and the certificate Fulcio issues
is short-lived. Do not create a long-lived cosign key pair for this project.

### 3. Install the tooling you will verify with

```bash
cosign version
gh --version
python -m pip install build twine
```

`cosign` is only needed to *verify* from a workstation; the workflow uses the
sigstore action rather than a locally installed binary.

## Pre-release checklist

Run all of it from a clean checkout of the commit you intend to tag.

```bash
PYTHONPATH=. python -m pytest tests/ -q
python -m ruff check .
python -m mypy --config-file mypy.ini
python scripts/check_api_surface.py
python tests/harness.py
PYTHONPATH=. python -m pytest tests/test_cross_language_keys.py -q
cd packages/agentguard-js && npm ci && npm test && cd ../..
```

Then the judgement calls that no command can make for you:

- [ ] `python scripts/check_api_surface.py` exits `0`. If it does not, the break
      is either unintended — fix it — or intended, in which case the version
      bump must be a **major** and `CHANGELOG.md` must list every removal under
      `Breaking`.
- [ ] **No digest in `tests/fixtures/key_vectors.json` changed.** `git diff` that
      file against the previous tag. A changed digest means every customer's
      stored keys stop matching and their next call re-executes a real action.
      That is a major version plus a migration note, no exceptions. See
      [the API freeze](api-freeze.md#a-changed-dedup-key-is-a-breaking-change).
- [ ] `tests/harness.py` reports recall `1.0` and false-block rate `0.0`.
- [ ] `CHANGELOG.md` has a section for this version, with a `Breaking` subsection
      if anything above applies, and each breaking entry names its remedy
      ("flush the dedup store", and so on).
- [ ] `version` in `pyproject.toml` and `__version__` in
      `agentguard/__init__.py` agree and match the tag.
- [ ] `benchmarks/results.json` was regenerated on this machine if any published
      number changed, via `python benchmarks/bench_throughput.py` and
      `python scripts/update_readme_bench.py`.

Draft the notes:

```bash
python scripts/release_notes.py v0.7.0 HEAD --output release-notes.md
```

Read what it produces. It groups by Conventional Commit type and puts anything
that does not parse under "Other changes" rather than dropping it, so an
unhelpful subject line shows up as an unhelpful bullet. Edit it by hand before
publishing — a generated note is a starting point, not the note.

## Cutting the release

### 1. Tag

```bash
git tag -s v1.0.0 -m "v1.0.0"
git push origin v1.0.0
```

Sign the tag (`-s`). The tag signature and the artifact signatures are separate
guarantees and you want both; the tag proves who asked for the release, the
artifact bundle proves what came out of it.

### 2. The release workflow

Create `.github/workflows/release.yml`. The shape below is what trusted
publishing requires; adjust the build steps to the project rather than the
permissions.

```yaml title=".github/workflows/release.yml — to be created"
name: Release

on:
  push:
    tags: ["v*"]

permissions:
  contents: read

jobs:
  build:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      id-token: write          # Sigstore signing
      attestations: write      # GitHub artifact attestations
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install build
      - run: python -m build
      - uses: actions/attest-build-provenance@v3
        with:
          subject-path: "dist/*"
      - uses: sigstore/gh-action-sigstore-python@v4
        with:
          inputs: ./dist/*.tar.gz ./dist/*.whl
          # Keep bundles out of dist/: the publish step uploads that whole
          # directory and PyPI rejects a file it does not recognise.
          release-signing-artifacts: false
      - run: mkdir -p signatures && mv dist/*.sigstore.json signatures/
      - uses: actions/upload-artifact@v4
        with:
          name: dist
          path: dist/
      - uses: actions/upload-artifact@v4
        with:
          name: signatures
          path: signatures/

  publish:
    needs: build
    runs-on: ubuntu-latest
    environment: pypi          # the required-reviewer gate
    permissions:
      id-token: write          # mandatory for trusted publishing
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: dist
          path: dist/
      - uses: pypa/gh-action-pypi-publish@release/v1
```

Three things to get right, because they are the ones people get wrong:

- `id-token: write` must be set **at the job level**, not the workflow level.
  Granting it workflow-wide hands an OIDC token to every job that runs.
- The publish job must download the artifacts the signed build produced. If it
  rebuilds, the attestations describe files nobody published.
- Do not pass a username, password or API token to
  `pypa/gh-action-pypi-publish`. Supplying one disables trusted publishing and
  with it the automatic attestations.
- **Nothing but distributions may be left in `dist/`.** The publish action
  uploads the whole directory, and a stray `.sigstore.json` makes the upload
  fail. Move the bundles aside before publishing, as above, or point the action
  at a `packages-dir` that holds only the wheel and sdist.

Pin each action to the major tag you verified rather than copying the versions
here on trust. These were current when the page was written and the actions move
independently of AgentGuard.

Upload the `.sigstore.json` bundles to the GitHub release alongside the
distributions, so somebody holding only a downloaded tarball can still verify it.

### 3. Publish the GitHub release

```bash
gh release create v1.0.0 \
  --title "v1.0.0" \
  --notes-file release-notes.md \
  dist/* signatures/*.sigstore.json
```

The two globs must not overlap. `gh release create` rejects a duplicate asset
name, which is the other reason the bundles live in their own directory.

### 4. The npm package

The TypeScript SDK versions independently of the Python package — the only
guarantee between them is key compatibility (see
[TypeScript SDK](typescript.md#versioning)). Publish it only when its own tests
pass against the current `tests/fixtures/key_vectors.json`.

```bash
cd packages/agentguard-js
npm ci
npm test
npm publish --provenance --access public
```

`--provenance` requires the publish to run from a CI workflow with
`id-token: write`; it does nothing from a workstation. Prefer a workflow.

## Verifying a release

Give these to anyone who asks "how do I know this wheel is yours?".

### Cosign bundle

```bash
cosign verify-blob agentguard-1.0.0-py3-none-any.whl \
  --bundle agentguard-1.0.0-py3-none-any.whl.sigstore.json \
  --certificate-identity "https://github.com/abhaysachan007/agentguard/.github/workflows/release.yml@refs/tags/v1.0.0" \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com"
```

The `--certificate-identity` must name the workflow path and the exact ref. A
verification that passes against *any* identity proves nothing: it says the file
was signed by somebody with a Sigstore certificate, not by this project.

### GitHub attestation

```bash
gh attestation verify agentguard-1.0.0-py3-none-any.whl \
  --repo abhaysachan007/agentguard
```

### PyPI attestation

Published files show their attestation and the publishing identity on their
PyPI page; PyPI verifies the attestation at upload time against the trusted
publisher the maintainer configured, so a mismatch is rejected rather than
published.

## After the release

- [ ] `pip install agentguard==1.0.0` into a clean virtualenv, then run
      `python -m agentguard` and `agentguard verify` on a sample trail. Install
      the artifact you published, not the checkout.
- [ ] Confirm the published wheel contains `agentguard/py.typed`; without it,
      downstream type checkers silently ignore the package's annotations.
- [ ] Open the next `## [Unreleased]` section in `CHANGELOG.md`.
- [ ] Re-run `python scripts/check_api_surface.py` on `main` so the snapshot the
      next cycle compares against is the released one.

## If a release has to be pulled

Yank, do not delete. Yanking leaves the files in place so existing pins keep
resolving, while preventing new installs from selecting the version.

```bash
# On PyPI: project page -> Manage -> Releases -> Yank, with a reason.
npm deprecate agentguard@1.0.0 "yanked: see GitHub release notes"
```

Never re-upload different bytes under a version that already published. PyPI
rejects it, and the signatures and attestations for the original files would no
longer describe what is being served. Cut a new patch version instead.

If the reason for pulling is a changed dedup key that shipped without a major
bump, the release note for the replacement must say so explicitly, and must tell
operators to flush their dedup store. An operator who does not know their keys
changed has no way to discover it before the duplicate executes.
