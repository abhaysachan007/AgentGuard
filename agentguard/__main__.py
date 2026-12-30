"""`python -m agentguard` — run the 20-second demo.

Shows the 2-charges-to-1-charge pitch in a terminal. Also what the README GIF
captures.
"""
from __future__ import annotations

import sys
from typing import Any

from agentguard import Guard, SQLiteStore


class _AirlineAPI:
    def __init__(self) -> None:
        self.bookings: list[tuple[str, str, str, str]] = []
        self.charges_usd = 0

    def book(self, *, passenger: str, origin: str, destination: str,
             date: str) -> dict[str, Any]:
        self.bookings.append((passenger, origin, destination, date))
        self.charges_usd += 500
        return {"booking_id": f"BK-{len(self.bookings):04d}", "status": "confirmed"}


def _run() -> int:
    print("AgentGuard demo — two agents, one booking, dropped ack\n")

    api = _AirlineAPI()
    api.book(passenger="Ada", origin="LHR", destination="JFK", date="2027-01-15")
    api.book(passenger="Ada", origin="LHR", destination="JFK", date="2027-01-15")
    print(f"  Without AgentGuard: {len(api.bookings)} bookings, ${api.charges_usd} charged")

    api = _AirlineAPI()
    guard = Guard(store=SQLiteStore(":memory:"))

    def _safe(params: dict[str, Any]) -> Any:
        return guard.run(
            action_type="book_flight", resource="airline.book",
            business_params=params,
            fn=lambda: api.book(
                passenger=params["passenger"], origin=params["from"],
                destination=params["to"], date=params["date"],
            ),
        )

    _safe({"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15",
           "request_id": "req_a"})
    _safe({"passenger": "ADA", "from": "LHR", "to": "JFK", "date": "2027-01-15",
           "request_id": "req_b"})
    print(f"  With AgentGuard:    {len(api.bookings)} booking,  ${api.charges_usd} charged")

    print("\n  Install:  pip install agentguard")
    print("  Docs:     https://github.com/abhaysachan007/agentguard")
    return 0


if __name__ == "__main__":
    sys.exit(_run())
