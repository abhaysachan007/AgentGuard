# Launch day — hour-by-hour checklist + reply templates

Timezone: **US Eastern.** Pick Tuesday or Wednesday (never Monday, never Friday).

## T-24h · the night before

- [ ] `git push` complete. CI green.
- [ ] `pip install agentguard==0.2.0` works in a fresh venv.
- [ ] GIF embedded above the fold in README. Open the repo on mobile, confirm it loads.
- [ ] LangChain cookbook PR drafted (not submitted yet).
- [ ] CrewAI PR drafted (not submitted yet).
- [ ] Post-01 and post-02 copy in a note app, ready to paste.
- [ ] Sleep.

## T-0 · 08:30 ET · Show HN

- [ ] Submit at **news.ycombinator.com/submit**.
- **Title:** `Show HN: AgentGuard – idempotency SDK so agents don't charge the card twice`
- **URL:** `https://github.com/abhaysachan007/agentguard`
- **First comment** (under your own post, do this before any engagement):

> Hey HN — I built this after a production agent of ours double-charged a customer. Hashing the request bytes misses it because LLMs regenerate JSON differently every retry. AgentGuard fingerprints the *intent* instead.
>
> `pip install agentguard` · zero required deps · SQLite for dev, Postgres/Redis/DynamoDB/D1 for prod · LangChain/CrewAI/OpenAI-tools/LlamaIndex adapters. Apache-2.0.
>
> The 20-second demo: `python -m agentguard` after install, or watch the GIF in the README.
>
> Happy to answer anything — writeup of the false-block tradeoff is the second link in the README.

## T+0h to T+3h · camp on it

Don't post anywhere else yet. Reply to every HN comment within **15 minutes**. Reply templates below.

## T+2h · 10:30 ET · r/LLMDevs

- [ ] Title: `AgentGuard: a small Python library to stop agents from double-charging / double-booking`
- [ ] Body: lead with the GIF. Link the HN post ("live discussion here").

## T+3h · 11:30 ET · r/LocalLLaMA

- [ ] Title: `Idempotency for agents – one decorator, your retries never double-execute`
- [ ] Body: shorter; LocalLLaMA likes code-first. Paste the 6-line snippet from README.

## T+5h · 13:30 ET · LinkedIn + Twitter/X

- **LinkedIn post:** post-01 copy, trimmed to 1300 chars. Link repo.
- **Twitter thread:** 6 tweets, GIF in the first, each tweet one of:
  1. The pitch + GIF
  2. The problem (byte hash fails)
  3. The fix (canonicalize intent)
  4. Code snippet
  5. What it is NOT (not a cache, not a guardrail, not an audit log)
  6. The repo link

## T+8h · 16:30 ET · dev.to + personal blog

Cross-post post-01 and post-02 as canonical links to the repo.

---

## Reply templates — the top 5 predicted comments

### "Isn't this just an Idempotency-Key?"

> Great question — it's what an Idempotency-Key should be for agent traffic.
>
> The classic pattern is: client computes `sha256(request_body)` and sends it as `Idempotency-Key`. For software-written clients that works. For agents it misses almost every real duplicate, because the LLM regenerates the request body with reordered fields, new request IDs, and reworded prose on every retry. Different bytes → different hash → two charges.
>
> AgentGuard does the same thing semantically — pass the canonicalized *intent* through SHA-256 — but canonicalization happens per action type. [There's a short technical writeup here.](https://github.com/abhaysachan007/agentguard/blob/main/docs/launch/post-02-why-byte-hashing-fails.md)

### "Why not just use Portkey / LiteLLM / Guardrails?"

> Different problem. Portkey ($15M), LiteLLM ($16M), Guardrails ($7.5M) own spend governance and prompt-injection filtering. Those are legit products — AgentGuard isn't trying to compete.
>
> The specific thing nobody shipped a focused tool for is **idempotency / duplicate-side-effect prevention**. Every one of those providers will happily execute both halves of a retry pair twice if your agent regenerates the JSON. That's the one gap AgentGuard fills.

### "Postgres connection per call — latency?"

> Pooling is in since v0.2 via `psycopg_pool.ConnectionPool` — install `agentguard[postgres]` and it's wired automatically. Constructor takes `min_connections` and `max_connections`.
>
> Benchmarks on local SQLite are in the README: ~68μs p50 in-memory, ~130μs p50 on disk, ~29μs for the MemoryStore. Postgres depends on your network; we publish the raw benchmark script so you can measure on your infra.

### "Doesn't this just cache?"

> Caches store "I computed X, here's the answer." AgentGuard stores "I DID X in the real world, don't do it again." Different guarantee: a cache is an optimization, AgentGuard is correctness. It also fails-safe when the store is down (raises) — a cache almost never does.

### "What if the agent picks the wrong action?"

> Fair — AgentGuard will faithfully execute the wrong action exactly once. We don't filter what the agent decides. Guardrails products (Guardrails AI, Lakera, Invariant) own that layer.

---

## If HN goes negative

Don't argue the tool. Argue the problem. Ask the critic: "Have you seen agents retry a side-effecting call? What did you do?" You'll either get a better design idea or a validation anecdote. Both help.

## If HN goes silent (< 10 points in 2 hours)

Don't repost. Pivot effort to r/LLMDevs and Twitter. The post stays searchable. Open the LangChain and CrewAI PRs on T+24h — they're the distribution channel that matters longer term.

## End of day — write it down

Append to `docs/launch/launch-retro.md`:
- Final HN points, rank, comment count
- Top-3 comment themes
- Reddit upvotes per sub
- PyPI downloads (`pypistats recent agentguard`)
- GitHub stars at EOD
- What to fix for the next product launch
