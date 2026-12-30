"""The 48h demo — the entire pitch as a passing test.

Two agents, one booking, a dropped ack.
Agent A calls book_flight; the response is lost after the booking commits;
A retries (or hands off to Agent B).

Without AgentGuard: two bookings.
With it: the fingerprint matches and the second call returns the first result.
"""
from __future__ import annotations

from agentguard import Guard, SQLiteStore


class FlightBookingAPI:
    """Stand-in for a real airline booking endpoint. Counts real executions."""

    def __init__(self) -> None:
        self.bookings: list[dict] = []
        self.charges: list[int] = []

    def book(self, *, passenger: str, origin: str, destination: str, date: str) -> dict:
        booking_id = f"BK-{len(self.bookings) + 1:04d}"
        self.bookings.append({
            "id": booking_id,
            "passenger": passenger,
            "from": origin,
            "to": destination,
            "date": date,
        })
        self.charges.append(50000)  # $500 in cents
        return {"booking_id": booking_id, "status": "confirmed"}


def _agent_a_params() -> dict:
    """What Agent A sends — includes volatile request_id and timestamp."""
    return {
        "passenger": "Ada Lovelace",
        "from": "LHR",
        "to": "JFK",
        "date": "2027-01-15",
        "request_id": "req_aaa_001",
        "timestamp": "2026-12-07T10:00:00Z",
    }


def _agent_b_params() -> dict:
    """What Agent B sends after handoff — reworded and reordered, same intent."""
    return {
        # Same semantic payload; different wire representation.
        "to": "JFK",
        "from": "LHR",
        "passenger": "ADA LOVELACE",  # different case
        "date": "2027-01-15T00:00:00",  # different serialization
        "request_id": "req_bbb_002",  # different request id
        "timestamp": "2026-12-07T10:00:04Z",
        "retry_count": 1,
    }


def test_without_agentguard_two_charges():
    """Baseline: raw retry → two bookings, two charges. This is the bug."""
    api = FlightBookingAPI()
    api.book(**{k: v for k, v in _agent_a_params().items()
                if k in ("passenger", "date")} | {"origin": "LHR", "destination": "JFK"})
    api.book(**{k: v for k, v in _agent_b_params().items()
                if k in ("passenger", "date")} | {"origin": "LHR", "destination": "JFK"})
    assert len(api.bookings) == 2
    assert sum(api.charges) == 100_000  # $1000 — the user has been double-charged


def test_with_agentguard_one_charge():
    """With AgentGuard: fingerprint matches → one booking, one charge."""
    api = FlightBookingAPI()
    guard = Guard(store=SQLiteStore(":memory:"))

    def _book(params):
        return guard.run(
            action_type="book_flight",
            resource="airline.book",
            business_params=params,
            fn=lambda: api.book(
                passenger=params["passenger"],
                origin=params.get("from", params.get("origin")),
                destination=params.get("to", params.get("destination")),
                date=params["date"],
            ),
        )

    r1 = _book(_agent_a_params())
    r2 = _book(_agent_b_params())

    assert len(api.bookings) == 1, f"Expected 1 booking, got {len(api.bookings)}"
    assert sum(api.charges) == 50_000, "User should be charged exactly once"
    assert r1 == r2, "Second caller must receive the first result (replay)"


def test_legitimate_repeat_across_scopes_passes_through():
    """False-block check: same intent in a different workflow run SHOULD execute again."""
    api = FlightBookingAPI()
    guard = Guard(store=SQLiteStore(":memory:"))
    params = _agent_a_params()

    def _book(scope):
        return guard.run(
            action_type="book_flight",
            resource="airline.book",
            business_params=params,
            scope=scope,
            fn=lambda: api.book(
                passenger=params["passenger"],
                origin="LHR",
                destination="JFK",
                date=params["date"],
            ),
        )

    _book(scope="workflow-run-1")
    _book(scope="workflow-run-2")

    assert len(api.bookings) == 2, "Different scopes must not merge"
