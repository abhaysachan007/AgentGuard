# PR draft — LangChain cookbook: idempotent tool calls

**Title:** `docs: add cookbook for idempotent tool calls with AgentGuard`

**Repo:** `langchain-ai/langchain`

**Path:** `cookbook/agentguard_idempotent_tools.ipynb` (notebook) + short `.md`
sibling for the search index.

---

## PR body

Agent tools that perform side effects (payments, bookings, emails) can
execute the same real action twice when a request is retried after a dropped
ack, a process crashes, or one agent hands off to another. Byte-level
request hashing misses this because the agent regenerates slightly different
JSON each time.

This cookbook demonstrates **AgentGuard**, a small library that wraps a
LangChain tool with an intent-based idempotency guard. One decorator; a
retried or handed-off call returns the first result instead of executing
again.

### What's in the PR

- `cookbook/agentguard_idempotent_tools.ipynb` — ~90 lines, runs end-to-end,
  prints `2 bookings → 1 booking`.
- `cookbook/agentguard_idempotent_tools.md` — the same as a text page, so
  it surfaces in the docs search.

### What it adds

```python
from langchain_core.tools import tool
from agentguard import Guard
from agentguard.adapters.langchain import guarded_tool

guard = Guard()

@guarded_tool(
    guard=guard,
    action_type="book_flight",
    resource="airline.book",
    extract_params=lambda passenger, origin, destination, date: {
        "passenger": passenger, "from": origin,
        "to": destination, "date": date,
    },
)
@tool
def book_flight(passenger: str, origin: str, destination: str, date: str) -> dict:
    return airline.book(passenger, origin, destination, date)
```

### Scope

- No new dep in `langchain` itself — AgentGuard is an optional user install.
- No code changes to `langchain` core. Documentation only.
- Example is runnable on CPU with no external services; uses an in-memory
  airline stand-in.

### Testing

- Notebook runs end-to-end via `nbval`.
- Matches the style of existing cookbook notebooks (`cookbook/` entries
  use LLMs; this one is pure tool / adapter demo).

### Discussion

Happy to split the notebook into a shorter runnable example and a longer
how-to if that fits the cookbook format better. Also happy to add CrewAI
and OpenAI-tool-calling variants to a sibling notebook if useful.
