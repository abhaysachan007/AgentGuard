"""The README GIF script. Run:  python examples/two_agents_one_booking.py"""
from __future__ import annotations

from agentguard import Guard, SQLiteStore


class AirlineAPI:
    def __init__(self):
        self.bookings = []
        self.charges_usd = 0

    def book(self, *, passenger, origin, destination, date):
        self.bookings.append((passenger, origin, destination, date))
        self.charges_usd += 500
        return {"booking_id": f"BK-{len(self.bookings):04d}", "status": "confirmed"}


def without_agentguard():
    api = AirlineAPI()
    # Agent A books.
    api.book(passenger="Ada", origin="LHR", destination="JFK", date="2027-01-15")
    # Ack dropped. Agent B retries the same intent.
    api.book(passenger="Ada", origin="LHR", destination="JFK", date="2027-01-15")
    return api


def with_agentguard():
    api = AirlineAPI()
    guard = Guard(store=SQLiteStore(":memory:"))

    def _safe_book(params):
        return guard.run(
            action_type="book_flight", resource="airline.book",
            business_params=params,
            fn=lambda: api.book(
                passenger=params["passenger"],
                origin=params["from"],
                destination=params["to"],
                date=params["date"],
            ),
        )

    _safe_book({"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15",
                "request_id": "req_a", "timestamp": "t1"})
    _safe_book({"passenger": "ADA", "from": "LHR", "to": "JFK", "date": "2027-01-15",
                "request_id": "req_b", "timestamp": "t2"})  # retry after dropped ack
    return api


if __name__ == "__main__":
    bad = without_agentguard()
    good = with_agentguard()
    print(f"Without AgentGuard: {len(bad.bookings)} bookings, ${bad.charges_usd} charged")
    print(f"With AgentGuard:    {len(good.bookings)} bookings, ${good.charges_usd} charged")
