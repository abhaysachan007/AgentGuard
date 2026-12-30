"""Adapter tests — the framework-independent contract."""
from __future__ import annotations

from agentguard import Guard
from agentguard.adapters.crewai import guarded_crewai_tool
from agentguard.adapters.langchain import guarded_tool
from agentguard.adapters.openai_tools import guarded
from agentguard.stores.memory import MemoryStore


class _FakeLCTool:
    def __init__(self, fn): self._run = fn


def test_langchain_adapter_dedups():
    state = {"n": 0}
    tool = _FakeLCTool(lambda r, a, c: state.__setitem__("n", state["n"] + 1) or {"id": state["n"]})
    guarded_tool(
        guard=Guard(store=MemoryStore()),
        action_type="charge_card", resource="stripe",
        extract_params=lambda r, a, c: {"recipient": r, "amount": a, "currency": c},
    )(tool)
    tool._run("acme", 10.00, "USD")
    tool._run("ACME", "10.0", "usd")
    assert state["n"] == 1


def test_openai_tools_adapter_dedups():
    state = {"n": 0}

    @guarded(
        action_type="send_email", resource="smtp",
        extract_params=lambda args: args,
        guard=Guard(store=MemoryStore()),
    )
    def send(args):
        state["n"] += 1
        return {"message_id": f"m_{state['n']}"}

    send({"to": "A.B+promo@gmail.com", "subject": "Hi", "body": "x" * 42})
    send({"to": "ab@gmail.com",        "subject": "HI",  "body": "x" * 55})
    # Gmail canonicalization strips dots and +tags → same recipient
    # subject normalized; body length bucket same (both <100 chars)
    assert state["n"] == 1


def test_crewai_adapter_dedups():
    state = {"n": 0}

    def real(to, amount):
        state["n"] += 1
        return {"id": state["n"]}

    wrapped = guarded_crewai_tool(
        guard=Guard(store=MemoryStore()),
        action_type="charge_card", resource="bank",
        extract_params=lambda to, amount: {"recipient": to, "amount": amount, "currency": "USD"},
    )(real)

    wrapped("acme", 100)
    wrapped("ACME", 100.0)
    assert state["n"] == 1


class _RunOnlyTool:
    def __init__(self, fn):
        self._impl = fn
    def run(self, *a, **kw):
        return self._impl(*a, **kw)


def test_langchain_patches_run_when_no_underscore_run():
    # Capturing one attribute but patching the other caused run->_run->run
    # recursion; the fallback-to-run path must patch the same attr it captured.
    state = {"n": 0}
    tool = _RunOnlyTool(lambda r, a, c: state.__setitem__("n", state["n"] + 1) or {"id": state["n"]})
    guarded_tool(
        guard=Guard(store=MemoryStore()),
        action_type="charge_card", resource="stripe",
        extract_params=lambda r, a, c: {"recipient": r, "amount": a, "currency": c},
    )(tool)
    tool.run("acme", 10.00, "USD")
    tool.run("ACME", "10.0", "usd")
    assert state["n"] == 1
