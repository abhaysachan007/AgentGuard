# FLOW

How user data moves through AgentGuard.

## Happy path — single caller

```
Agent → adapter.extract_params(call_args)
      → Guard.run(action_type, resource, params, fn)
          → fingerprint(params)            # pure, no I/O
          → store.try_claim(key)           # atomic INSERT
          → [None]                          # we won the race
          → fn()                            # the real side effect
          → store.mark_succeeded(key, result)
          → return result
```

## Duplicate — dropped ack, same caller retries

```
Call 1: Agent → ... → store.try_claim(k) → None → fn() runs → stored
                      (ack to agent is dropped — network)
Call 2: Agent → ... → store.try_claim(k) → Record(SUCCEEDED, result)
                      → return result        # replay, no fn() call
```

## Handoff — Agent A → Agent B, same intent

```
A: ...try_claim(k) → None → fn() → mark_succeeded
B: ...try_claim(k) → Record(SUCCEEDED) → replay
```

## Concurrent — two agents start the same action simultaneously

```
A: try_claim(k) → None (A wins the insert)
   fn() starts, takes 500ms
B: try_claim(k) → Record(IN_FLIGHT, actor=A)
   Guard._wait_for_completion polls store
A: mark_succeeded
B: poll sees SUCCEEDED → return A's result
```

## Crash — process dies mid-execution

```
A: try_claim(k) → None
   fn() starts
   process killed (SIGKILL)
   Record(IN_FLIGHT) stays in store
...later...
C: try_claim(k) → store TTL expired record → None (C can claim)
   OR: Record(IN_FLIGHT) still live → waiter times out → raise
```

## Failure — fn() raises

```
A: try_claim(k) → None
   fn() raises
   mark_failed(k) → DELETES record
   re-raise to caller
Retry: try_claim(k) → None → fn() runs fresh
```

## Confirm-on-destructive — high-value action

```
A: Guard.run(action_type="charge_card", ...)
   action_type ∈ destructive_actions and no prior record
   confirm_hook(action, params) → True/False
     True  → proceed as happy path
     False → raise DuplicateBlocked
```

## Legitimate repeat — same intent, different scope

```
Run 1: Guard.run(..., scope="workflow-run-1") → fn() executes
Run 2: Guard.run(..., scope="workflow-run-2") → fn() executes again
```

Scope isolates runs. Different `scope` → different fingerprint → no merge.

## Recurring — monthly payment

```
Dec: Guard.run(..., dedup_window="2026-12") → fn() executes
Jan: Guard.run(..., dedup_window="2027-01") → fn() executes
```

Caller sets `dedup_window` to a time bucket; same intent in a new bucket is treated as a new action.
