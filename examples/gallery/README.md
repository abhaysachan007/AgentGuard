# Example gallery

One runnable example per adapter. Each prints a before/after: the same intent
issued twice **without** a guard executes twice, **with** a guard executes once.

None of the agent frameworks are installed to run these. Each example supplies a
small stub standing in for the one contract its adapter actually patches (the
attribute it looks for, or `call_tool` for MCP), so the example exercises the
real adapter and the real `Guard`, not a mock of them.

Run one:

```bash
PYTHONPATH=. python examples/gallery/mcp_server.py
```

Run them all:

```bash
for f in examples/gallery/*.py; do PYTHONPATH=. python "$f"; done
```

Every example ends in an `assert`, so a failure is a non-zero exit, not a
misleading line of output.

| Example | Adapter | Stubbed contract | What the retry changes |
|---|---|---|---|
| `langchain_tool.py` | `adapters/langchain.py` · `guarded_tool` | `BaseTool._run` | recipient case, `10.00` vs `"10.0"` |
| `crewai_tool.py` | `adapters/crewai.py` · `guarded_crewai_tool` | tool `_run` | email case, subject whitespace |
| `openai_tools_function.py` | `adapters/openai_tools.py` · `guarded` | none — a plain callable | passenger and airport case, a fresh `request_id` |
| `llama_index_tool.py` | `adapters/llama_index.py` · `guarded_llama_tool` | `FunctionTool.fn` | a fresh `request_id` |
| `mcp_server.py` | `adapters/mcp.py` · `guard_mcp_server` | `server.call_tool` | recipient case and number form; read-only tools pass through |
| `autogen_tool.py` | `adapters/autogen.py` · `guarded_autogen_tool` | `FunctionTool._func` | payee case, `2000` vs `2000.0` |
| `semantic_kernel_function.py` | `adapters/semantic_kernel.py` · `guarded_kernel_function` | `KernelFunction._function` | phone number formatting |
| `pydantic_ai_tool.py` | `adapters/pydantic_ai.py` · `guarded_pydantic_tool` | `Tool.function` | SKU case, `3` vs `"3"` |
| `haystack_tool.py` | `adapters/haystack.py` · `guarded_haystack_tool` | `Tool.function` | channel prefix, message whitespace |
| `langgraph_node.py` | `adapters/langgraph.py` · `guarded_node` | none — a node is `fn(state)` | nothing; the graph replays the step. `scope_key` keeps run-2 executing |
| `generic_tool.py` | `adapters/generic.py` · `wrap_callable_tool` | none — any callable | title and attendee case |

## Picking the action_type matters

The key comes from a per-action canonicalizer. `charge_card`, `send_email`,
`book_flight`, `place_order`, `send_slack`, `send_sms`, `create_calendar_event`
and friends ship with one. An action type with no canonicalizer falls back to
the default, which only strips volatile keys (`request_id`, `timestamp`,
`nonce`, …) — that is what `llama_index_tool.py` demonstrates. For anything
else, register your own; see `CANONICALIZER_GUIDE.md`.
