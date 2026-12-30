# MENTAL-MODEL

Plain-English system logic so you never lose control of your own app.

## The one-sentence version

AgentGuard watches an agent's tool calls and stops the second one from
running when the first one already did the same thing — even when the two
calls look different on the wire.

## How to think about it

Imagine a bouncer at the door of a side effect. Each caller shows a ticket.
The bouncer **doesn't look at the paper** — it looks at who, what, where, when,
and strips the smudges (timestamps, retry IDs, LLM phrasing). If two tickets
describe the same action, the first one gets in and the second one gets the
first one's receipt instead of entering.

## The three questions it answers

1. **Is this a new action, or a retry?** → by fingerprinting intent.
2. **If it's happening right now in another thread/process, what do I do?** → wait and replay.
3. **If it already finished, what do I return?** → the stored result.

## What it is NOT

- Not a cache. A cache stores "I computed X, here's the answer." This stores
  "I DID X in the real world, don't do it again."
- Not rate limiting. Rate limiting slows you down; this prevents duplication.
- Not an audit log. It stores results, not a trail. Audit comes from Valiron.
- Not a prompt-injection filter. Not a spend cap. Not a guardrail against
  bad agent decisions — if the agent picks the wrong action, we happily
  execute that wrong action exactly once.

## The one hard part

**The false-block.** The fingerprint has to be:
- loose enough that "charge Alice $10 USD" and "Charge ALICE 10 usd" are the same
- tight enough that "charge Alice $10 USD on Monday" and "charge Alice $10 USD on Friday" are different

That boundary moves per action type. Flight bookings are tight around dates;
payments are tight around amount+recipient; emails are loose about body but
tight about recipient+subject. There is no universal rule. The canonicalizer
library IS the product.

## When it will surprise you

- **Same intent, different workflow run:** will dedup unless you pass `scope`.
  Fix: callers pass `scope=workflow_run_id`.
- **Recurring payment:** will dedup across months unless you pass `dedup_window`.
  Fix: callers pass `dedup_window="2026-12"` or similar.
- **Agent reworded a payment destination:** might NOT dedup if the canonicalizer
  can't normalize both spellings. Fix: tighten the canonicalizer, add a test.
- **Store down:** everything fails loudly. That is correct. Fail-open would
  cause duplicates — the exact bug we exist to prevent.

## Who owns what

| Responsibility | Where it lives |
|---|---|
| "Should this action happen?" | The agent / user policy |
| "Has this action already happened?" | AgentGuard |
| "What are the side effects?" | The wrapped `fn` (user code) |
| "Was it logged for compliance?" | Valiron (separate project) |

## The 20-second pitch

> Agents retry. Agents hand off. Agents crash. Every one of those can double-charge
> a card or double-book a seat. Hashing the request bytes misses it because the
> agent regenerates JSON differently each time. AgentGuard fingerprints the
> *intent*, not the bytes. One decorator. Zero infra for dev.
> `2 charges → 1 charge`.
