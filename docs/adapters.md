# Framework adapters

An adapter wraps a framework's tool object so every invocation goes through
`Guard.run`. Adapters live in `agentguard/adapters/` and are the only place in
the package allowed to know a framework exists; nothing in `agentguard/` itself
imports one.

Each adapter is imported from its own module, never from the top-level package,
so a missing framework cannot break `import agentguard`.

| Framework | Module | Entry point |
|---|---|---|
| LangChain | `agentguard.adapters.langchain` | `guarded_tool`, `wrap_runnable` |
| LangGraph | `agentguard.adapters.langgraph` | `guarded_node` |
| CrewAI | `agentguard.adapters.crewai` | `guarded_crewai_tool` |
| OpenAI tool-calling | `agentguard.adapters.openai_tools` | `guarded` |
| LlamaIndex | `agentguard.adapters.llama_index` | `guarded_llama_tool` |
| MCP | `agentguard.adapters.mcp` | `guard_mcp_server`, `GuardedMCPClient` |
| AutoGen | `agentguard.adapters.autogen` | `guarded_autogen_tool` |
| Semantic Kernel | `agentguard.adapters.semantic_kernel` | `guarded_kernel_function` |
| Pydantic AI | `agentguard.adapters.pydantic_ai` | `guarded_pydantic_tool` |
| Haystack | `agentguard.adapters.haystack` | `guarded_haystack_tool` |
| Anything else | `agentguard.adapters.generic` | `wrap_callable_tool` |

Adapter modules are excluded from the strict mypy run (see `mypy.ini`), because
they type against framework objects the package does not depend on.

## The shared shape

Every tool adapter except `langgraph` and `mcp` takes the same five keyword
arguments:

| Argument | Meaning |
|---|---|
| `guard` | The `Guard` instance to route through |
| `action_type` | Selects the canonicalizer |
| `resource` | Endpoint or tool identifier |
| `extract_params` | Receives the tool call's `*args, **kwargs`, returns the business params |
| `scope` | Optional isolation key |

`extract_params` is where you decide what the framework's calling convention
actually means. A tool invoked as `send_email(to=..., subject=...)` wants
`lambda **kw: kw`; one invoked with a single dict argument wants
`lambda args: args`.

## Generic

`wrap_callable_tool` is the engine behind four of the adapters — AutoGen, Semantic Kernel, Pydantic AI and Haystack. It patches the
first callable attribute it finds on the tool object, in a given order, and
falls back to wrapping a plain callable.

```python
from agentguard import Guard
from agentguard.adapters.generic import wrap_callable_tool
from agentguard.stores import MemoryStore


class FakeTool:
    def __init__(self):
        self.calls = []

    def run(self, to, amount):
        self.calls.append((to, amount))
        return {"paid": amount}


tool = FakeTool()
wrap_callable_tool(
    tool,
    guard=Guard(store=MemoryStore()),
    action_type="payment",
    resource="ledger.pay",
    extract_params=lambda to, amount: {"to": to, "amount": amount},
)

print(tool.run("acct_1", 42.0))
print(tool.run("ACCT_1", 42))
print("real calls:", tool.calls)
```

```text
{'paid': 42.0}
{'paid': 42.0}
real calls: [('acct_1', 42.0)]
```

The second call differed in case and in `42` versus `42.0`; the payment
canonicalizer and the number normalization collapsed both.

Note what the wrapper does: it mutates the tool object in place and returns it.
If the framework holds another reference to the same object, that reference is
guarded too.

The default attribute order is `_run`, `run`, `func`, `fn`, `call`, `_call`,
`invoke`. Pass `attr_order=(...)` to change it; each framework adapter passes
the order appropriate to its own tool class.

## LangChain

```python title="requires langchain"
from agentguard import Guard, SQLiteStore
from agentguard.adapters.langchain import guarded_tool
from langchain_core.tools import tool


@guarded_tool(
    guard=Guard(store=SQLiteStore("agentguard.db")),
    action_type="book_flight",
    resource="airline.book",
    extract_params=lambda **kw: kw,
)
@tool
def book_flight(passenger: str, origin: str, destination: str, date: str) -> dict:
    ...
```

`@guarded_tool` goes **above** `@tool`: it needs the finished `BaseTool` object
so it can patch `_run`. It raises `TypeError` if the object has neither `_run`
nor `run`.

For a Runnable rather than a tool:

```python title="requires langchain"
from agentguard.adapters.langchain import wrap_runnable

wrap_runnable(my_chain, guard=guard, action_type="send_email",
              resource="smtp.send", extract_params=lambda inp: inp)
```

`wrap_runnable` patches `.invoke` only. An async chain's `.ainvoke` is not
wrapped.

## LangGraph

A node adapter rather than a tool adapter: the business params come from named
keys of the graph state, and `scope_key` names the state key holding the
run or thread id.

```python
from agentguard import Guard
from agentguard.adapters.langgraph import guarded_node
from agentguard.stores import MemoryStore

executed = []


@guarded_node(
    guard=Guard(store=MemoryStore()),
    action_type="charge_card",
    resource="stripe.charges.create",
    param_keys=("recipient", "amount", "currency"),
    scope_key="thread_id",
)
def charge_node(state):
    executed.append(state["thread_id"])
    return {**state, "charged": True}


state = {"recipient": "acct_1", "amount": 42, "currency": "usd",
         "thread_id": "run-1", "step": 3}
charge_node(state)
charge_node({**state, "step": 4})           # same run, retried node
charge_node({**state, "thread_id": "run-2"})  # a different run
print("executions:", executed)
```

```text
executions: ['run-1', 'run-2']
```

Setting `scope_key` is the point of this adapter. Without it the same intent in
a second graph run would be merged into the first — a false block on a
legitimate action.

## MCP

The highest-leverage adapter, because it guards tool calls for any MCP client
without touching the agent code.

```python
from agentguard import Guard
from agentguard.adapters.mcp import guard_mcp_server
from agentguard.stores import MemoryStore

log = []


class FakeServer:
    def call_tool(self, name, arguments=None):
        log.append(name)
        return {"ok": name}


server = guard_mcp_server(
    FakeServer(),
    guard=Guard(store=MemoryStore()),
    side_effecting={"charge_card"},
)

server.call_tool("charge_card", {"recipient": "acct_1", "amount": 42,
                                 "currency": "usd"})
server.call_tool("charge_card", {"recipient": "ACCT_1", "amount": 42.0,
                                 "currency": "USD", "request_id": "r2"})
server.call_tool("read_balance", {"account": "acct_1"})
server.call_tool("read_balance", {"account": "acct_1"})
print(log)
```

```text
['charge_card', 'read_balance', 'read_balance']
```

Only the names in `side_effecting` are deduped. Read-only tools pass through
untouched, and must: a second legitimate read that returned a cached first
answer would be silently stale data.

`action_type` is the tool's own name, so register a canonicalizer under that name
(or supply `extract_params`) rather than relying on the default. `resource`
becomes `"{resource_prefix}.{name}"`, defaulting to the `mcp` prefix.

`GuardedMCPClient` is the mirror image for the client side. It proxies every
other attribute through to the wrapped client via `__getattr__`.

## CrewAI, LlamaIndex, OpenAI tools

```python title="requires crewai"
from agentguard.adapters.crewai import guarded_crewai_tool

@guarded_crewai_tool(guard=guard, action_type="send_email", resource="smtp.send",
                     extract_params=lambda to, subject, body: {
                         "to": to, "subject": subject, "body": body})
@tool("send_email")
def send_email(to: str, subject: str, body: str) -> dict:
    ...
```

```python title="requires llama-index"
from agentguard.adapters.llama_index import guarded_llama_tool

guarded_llama_tool(guard=guard, action_type="place_order",
                   resource="shop.orders.create",
                   extract_params=lambda **kw: kw)(my_function_tool)
```

```python title="dispatch target for an OpenAI tool call"
from agentguard.adapters.openai_tools import guarded

@guarded(action_type="charge_card", resource="stripe.charge",
         extract_params=lambda args: args, guard=guard)
def charge_card(args: dict) -> dict:
    return stripe.Charge.create(**args)
```

`guarded` builds a default `Guard()` if you omit `guard=`, which means an
in-memory SQLite store private to that function. Pass one explicitly.

## Async

`AsyncGuard` provides the same execute-once semantics for an `async def`
side effect. There is no async adapter for any framework yet; wire it directly.

```python
import asyncio

from agentguard import AsyncGuard
from agentguard.stores import MemoryStore

calls = []


async def main():
    guard = AsyncGuard(store=MemoryStore())

    async def send():
        calls.append("sent")
        return {"message_id": "msg-1"}

    a = await guard.run(action_type="send_sms", resource="twilio.messages.create",
                        business_params={"to": "+1 555 0100", "body": "hi"},
                        fn=send)
    b = await guard.run(action_type="send_sms", resource="twilio.messages.create",
                        business_params={"to": "+15550100", "body": "hi"},
                        fn=send)
    return a, b


print(asyncio.run(main()), calls)
```

```text
({'message_id': 'msg-1'}, {'message_id': 'msg-1'}) ['sent']
```

`AsyncGuard` is deliberately a narrower object than `Guard`. It does **not**
accept `policy`, `audit_hook`, `persist_retry_attempts` or
`persist_retry_initial_delay`, it does not retry `mark_succeeded`, and its
`confirm_hook` must be an async callable. If you need the policy, the audit trail
or the persist retry, use `Guard`.

## Proxy mode

When a framework has no hook at all, the HTTP proxy is the fallback. It runs a
local server that forwards to an upstream and deduplicates on
`action_type="http_request"`.

```bash
python -m agentguard.proxy --target https://api.stripe.com --port 8787 --db agentguard-proxy.db
```

Point the SDK at `http://127.0.0.1:8787`. The proxy builds the key from the method, path and JSON body.

Three limits worth knowing before you rely on it:

- **The caller's `Idempotency-Key` header does not reach the key.** The proxy
  copies it into the business params as `_client_key`, but the `http_request`
  canonicalizer keeps only `method`, `url` and `body`, so it is discarded before
  hashing. Two requests with the same method, path and body collapse into one
  even when the client deliberately sent two different idempotency keys. If you
  rely on client-supplied keys, register your own `http_request` canonicalizer
  that keeps `_client_key`.
- The proxy replays only the upstream status and body. Other response headers
  are not stored or returned.
- It binds to `127.0.0.1` only.
