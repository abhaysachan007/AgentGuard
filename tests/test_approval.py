"""Approvals: asked once on first execution, never on replay, fail closed."""
from __future__ import annotations

import pytest

from agentguard import Guard
from agentguard.approval import (
    APPROVED,
    TIMED_OUT,
    ApprovalRequest,
    ApprovalResult,
    AutoApprove,
    CallbackApproval,
    confirm_hook,
)
from agentguard.errors import ApprovalError
from agentguard.guard import DuplicateBlocked
from agentguard.stores.memory import MemoryStore

_PARAMS = {"recipient": "acme", "amount": 5000, "currency": "USD"}


def _guard(hook):
    return Guard(store=MemoryStore(), confirm_hook=hook,
                 destructive_actions=["charge_card"])


def test_approval_asked_once_then_replay_is_silent():
    asked = []
    hook = confirm_hook(CallbackApproval(lambda r: asked.append(r) or True))
    guard = _guard(hook)
    n = {"c": 0}

    def charge():
        n["c"] += 1
        return {"id": n["c"]}

    guard.run(action_type="charge_card", resource="s", business_params=_PARAMS, fn=charge)
    guard.run(action_type="charge_card", resource="s", business_params=_PARAMS, fn=charge)

    assert n["c"] == 1
    assert len(asked) == 1, "a replay must never re-prompt a human"


def test_denied_approval_blocks_execution():
    from agentguard import DuplicateBlocked

    guard = _guard(confirm_hook(AutoApprove(approve=False)))
    ran = []
    with pytest.raises(DuplicateBlocked):
        guard.run(action_type="charge_card", resource="s",
                  business_params=_PARAMS, fn=lambda: ran.append(1))
    assert ran == []


def test_timeout_fails_closed():
    class _Timeout:
        def request(self, req, *, timeout_seconds):
            return ApprovalResult(state=TIMED_OUT, reason="nobody answered")

    assert not ApprovalResult(state=TIMED_OUT).ok
    hook = confirm_hook(_Timeout())
    assert hook("charge_card", _PARAMS) is False, "a timeout must never approve"


def test_backend_exception_surfaces_as_approval_error():
    def boom(req):
        raise RuntimeError("pager down")

    with pytest.raises(ApprovalError, match="approval callback failed"):
        CallbackApproval(boom).request(
            ApprovalRequest(action_type="charge_card", params=_PARAMS),
            timeout_seconds=1,
        )


def test_non_destructive_actions_never_ask():
    asked = []
    guard = _guard(confirm_hook(CallbackApproval(lambda r: asked.append(r) or True)))
    guard.run(action_type="book_flight", resource="x",
              business_params={"passenger": "Ada", "from": "LHR", "to": "JFK",
                               "date": "2027-01-15"},
              fn=lambda: {"ok": True})
    assert asked == []


def test_on_result_callback_receives_both():
    seen = []
    hook = confirm_hook(AutoApprove(), on_result=lambda req, res: seen.append((req, res)))
    hook("charge_card", _PARAMS)
    assert len(seen) == 1
    assert seen[0][1].state == APPROVED


# --- the gate hangs off winning the claim, not off a predictive get() ---------


def _gating_guard(store, prompts, *, decide=lambda a, p: True, ttl=None):
    def gate(action_type: str, params: object) -> bool:
        prompts.append(action_type)
        return decide(action_type, params)

    return Guard(store=store, default_ttl_seconds=ttl,
                 destructive_actions={"charge_card"}, confirm_hook=gate)


def _charge(guard, executions):
    return guard.run(action_type="charge_card", resource="stripe",
                     business_params=_PARAMS,
                     fn=lambda: (executions.append(1), {"id": len(executions)})[1])


def test_an_expired_record_re_prompts_before_charging_again(tmp_path) -> None:
    """Every execution gets its own approval, even after a ttl lapse.

    The gate used to ask `store.get`, which returned an expired-but-unswept
    record; the prompt was skipped, then try_claim swept the row and executed.
    One approval, two charges.
    """
    from agentguard.store import SQLiteStore

    prompts: list[str] = []
    executions: list[int] = []
    guard = _gating_guard(SQLiteStore(str(tmp_path / "t.db")), prompts, ttl=1)

    _charge(guard, executions)
    assert (len(prompts), len(executions)) == (1, 1)

    import time
    time.sleep(1.4)
    _charge(guard, executions)
    assert len(executions) == 2, "the expired intent should execute again"
    assert len(prompts) == 2, "the second charge executed without an approval"


def test_replay_never_re_prompts() -> None:
    prompts: list[str] = []
    executions: list[int] = []
    guard = _gating_guard(MemoryStore(), prompts)
    for _ in range(3):
        _charge(guard, executions)
    assert len(executions) == 1
    assert len(prompts) == 1


def test_a_denial_releases_the_claim_and_is_not_cached() -> None:
    prompts: list[str] = []
    executions: list[int] = []
    decision = {"ok": False}
    guard = _gating_guard(MemoryStore(), prompts,
                          decide=lambda a, p: decision["ok"])

    with pytest.raises(DuplicateBlocked):
        _charge(guard, executions)
    assert executions == []

    decision["ok"] = True
    _charge(guard, executions)
    assert len(executions) == 1, "a denial must not wedge the intent"
    assert len(prompts) == 2, "the retry must be re-asked, not auto-blocked"


def test_an_approval_backend_that_raises_neither_executes_nor_wedges() -> None:
    prompts: list[str] = []
    executions: list[int] = []
    boom = {"raise": True}

    def gate(action_type: str, params: object) -> bool:
        prompts.append(action_type)
        if boom["raise"]:
            raise RuntimeError("approval transport is down")
        return True

    guard = Guard(store=MemoryStore(), destructive_actions={"charge_card"},
                  confirm_hook=gate)

    with pytest.raises(RuntimeError):
        _charge(guard, executions)
    assert executions == [], "executed while approval was unavailable"

    boom["raise"] = False
    _charge(guard, executions)
    assert len(executions) == 1


def test_concurrent_duplicates_ask_one_human_once() -> None:
    import threading

    prompts: list[str] = []
    executions: list[int] = []
    lock = threading.Lock()

    def gate(action_type: str, params: object) -> bool:
        with lock:
            prompts.append(action_type)
        return True

    guard = Guard(store=MemoryStore(), destructive_actions={"charge_card"},
                  confirm_hook=gate)

    def worker() -> None:
        guard.run(action_type="charge_card", resource="stripe",
                  business_params=_PARAMS,
                  fn=lambda: (executions.append(1), {"id": 1})[1])

    threads = [threading.Thread(target=worker) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(executions) == 1
    assert len(prompts) == 1


def test_a_non_destructive_action_is_never_gated() -> None:
    prompts: list[str] = []
    guard = _gating_guard(MemoryStore(), prompts)
    guard.run(action_type="send_email", resource="ses",
              business_params={"to": "a@b.c"}, fn=lambda: {"ok": True})
    assert prompts == []


def test_poll_url_percent_encodes_id_and_key():
    # id/key embed the caller-supplied action_type; unencoded they inject path
    # segments or query params into the poll URL.
    from agentguard.approval import _poll_url
    url = _poll_url("https://host/status/{id}", id="../admin?x=1", key="k")
    assert "%2F" in url and "%3F" in url
    assert "/status/../admin" not in url
