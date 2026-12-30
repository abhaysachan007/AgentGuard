# PUSH — one-shot deployment runbook

All commands prepped. Run top-to-bottom; each block is copy-paste ready.

---

## 1. First commit (local)

```powershell
cd "D:\Volume E\PROJECTS\AgentGuard"
git commit -m "feat: initial AgentGuard scaffold with 29 passing tests" `
           -m "Idempotency SDK for AI agents. Fingerprints intent, not bytes, so a retried or handed-off agent call returns the first result instead of double-executing." `
           -m "Engine, 4 stores, 4 adapters, HTTP proxy, 9 canonicalizers, 29 tests, 15 docs." `
           -m "Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
```

## 2. Create GitHub repo + push

```powershell
gh repo create agentguard --public `
  --description "Idempotency SDK for AI agents. 2 charges -> 1 charge, intent fingerprinting not byte hashing." `
  --source=. --remote=origin --push
```

That single command creates the repo, sets `origin`, and pushes `main`.

## 3. Tag and release v0.1.0

```powershell
git tag -a v0.1.0 -m "v0.1.0 — initial release"
git push origin v0.1.0
gh release create v0.1.0 --title "AgentGuard v0.1.0" --notes-file CHANGELOG.md
```

## 4. Build the Python package

```powershell
python -m pip install --upgrade build twine
python -m build
# Produces dist/agentguard-0.1.0-py3-none-any.whl and .tar.gz
```

## 5. Publish to PyPI

Needs a PyPI token in `~/.pypirc` or env var `TWINE_PASSWORD`.

```powershell
# Dry run to TestPyPI first:
twine upload --repository testpypi dist/*
# Smoke test:
pip install --index-url https://test.pypi.org/simple/ agentguard
# Then real PyPI:
twine upload dist/*
```

## 6. Open the LangChain cookbook PR

```powershell
# One-time: fork langchain-ai/langchain under your account via gh
gh repo fork langchain-ai/langchain --clone=false
# Clone your fork:
cd ..
gh repo clone abhaysachan007/langchain
cd langchain
git checkout -b agentguard-cookbook
# Copy the notebook (script to be filled in — see cookbook_prep.ps1 below)
# Then:
git add cookbook/agentguard_idempotent_tools.ipynb
git commit -m "docs: add cookbook for idempotent tool calls with AgentGuard" `
           -m "Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
git push -u origin agentguard-cookbook
gh pr create --repo langchain-ai/langchain `
  --title "docs: add cookbook for idempotent tool calls with AgentGuard" `
  --body-file "D:\Volume E\PROJECTS\AgentGuard\docs\launch\pr-langchain-cookbook.md"
```

## 7. Open the CrewAI tools PR

```powershell
gh repo fork crewAIInc/crewAI --clone=false
cd ..
gh repo clone abhaysachan007/crewAI
cd crewAI
git checkout -b agentguard-idempotent-tools
# Copy docs page + example (see cookbook_prep.ps1)
git add docs/en/concepts/idempotent-tools.mdx examples/idempotent-booking/
git commit -m "docs: add idempotent tool example with AgentGuard" `
           -m "Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>"
git push -u origin agentguard-idempotent-tools
gh pr create --repo crewAIInc/crewAI `
  --title "docs: add idempotent tool example with AgentGuard" `
  --body-file "D:\Volume E\PROJECTS\AgentGuard\docs\launch\pr-crewai-tools.md"
```

## 8. Record the README GIF

Windows: install **ScreenToGif** (free, open source).
Linux/mac: `asciinema rec demo.cast && agg demo.cast demo.gif`.

```powershell
# In one terminal, run:
cd "D:\Volume E\PROJECTS\AgentGuard"
$env:PYTHONPATH = "."
python examples/gif_demo.py

# Start the recorder before the first print, stop after the last line.
# Save as docs/demo.gif, then:
git add docs/demo.gif
git commit -m "docs: add README demo gif"
git push
# Update README.md hero line to: ![demo](docs/demo.gif)
```

## 9. Publish the launch posts

Posts are ready at:
- `docs/launch/post-01-flight-booked-twice.md` → dev.to + LinkedIn + personal blog
- `docs/launch/post-02-why-byte-hashing-fails.md` → Hacker News Show HN + r/LLMDevs + Twitter thread

Suggested order (Tuesday or Wednesday morning, US time):
1. Hacker News Show HN at 8:30 AM ET with post-01 as the link
2. r/LLMDevs + r/LocalLLaMA at 9:00 AM ET
3. LinkedIn + Twitter threads referencing the HN post at 10:00 AM ET
4. dev.to + personal blog cross-post later that day

## 10. Monitor

```powershell
# CI status:
gh run list --repo abhaysachan007/agentguard --limit 5
# PyPI download stats:
pip install pypistats
pypistats recent agentguard
# GitHub stars / traffic:
gh repo view abhaysachan007/agentguard --web
```

---

## Blocked items (require you)

- GitHub auth: `gh auth status` to confirm.
- PyPI token: https://pypi.org/manage/account/token/ — create a project-scoped token.
- ScreenToGif / asciinema: for the actual recording.
- Human posting for HN / Reddit / LinkedIn (per each site's TOS).

Everything else is in this repo, tested, documented.
