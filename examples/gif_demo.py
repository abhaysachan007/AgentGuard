"""The 20-second GIF script.

Run with asciinema / ScreenToGif / a terminal recorder:
    python examples/gif_demo.py

Output is paced with deliberate pauses so the GIF reads cleanly.
"""
from __future__ import annotations

import time

from agentguard import Guard, SQLiteStore


def _print(msg: str, pause: float = 0.6) -> None:
    print(msg, flush=True)
    time.sleep(pause)


class AirlineAPI:
    def __init__(self):
        self.bookings = []
        self.charges_usd = 0

    def book(self, *, passenger, origin, destination, date):
        self.bookings.append((passenger, origin, destination, date))
        self.charges_usd += 500
        return {"booking_id": f"BK-{len(self.bookings):04d}", "status": "confirmed"}


def main() -> None:
    _print("$ python two_agents_one_booking.py", 0.8)
    _print("", 0.3)
    _print("--- WITHOUT AgentGuard ---", 0.5)

    api = AirlineAPI()
    _print("Agent A: book_flight(Ada, LHR -> JFK, 2027-01-15)")
    api.book(passenger="Ada", origin="LHR", destination="JFK", date="2027-01-15")
    _print("  -> booking BK-0001 confirmed")
    _print("  !! network dropped the ack !!", 0.9)
    _print("Agent B (retry): book_flight(ADA, LHR -> JFK, 2027-01-15)")
    api.book(passenger="Ada", origin="LHR", destination="JFK", date="2027-01-15")
    _print("  -> booking BK-0002 confirmed", 0.9)
    _print(f"Result: {len(api.bookings)} bookings, ${api.charges_usd} charged", 1.2)
    _print("")

    _print("--- WITH AgentGuard ---", 0.5)
    api = AirlineAPI()
    guard = Guard(store=SQLiteStore(":memory:"))

    def _safe(params):
        return guard.run(
            action_type="book_flight", resource="airline.book",
            business_params=params,
            fn=lambda: api.book(
                passenger=params["passenger"], origin=params["from"],
                destination=params["to"], date=params["date"],
            ),
        )

    _print("Agent A: book_flight(Ada, LHR -> JFK, 2027-01-15)")
    _safe({"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15",
           "request_id": "req_a"})
    _print("  -> booking BK-0001 confirmed")
    _print("  !! network dropped the ack !!", 0.9)
    _print("Agent B (retry): book_flight(ADA, LHR -> JFK, 2027-01-15)")
    _safe({"passenger": "ADA", "from": "LHR", "to": "JFK", "date": "2027-01-15",
           "request_id": "req_b"})
    _print("  -> replayed BK-0001 (no second booking)", 0.9)
    _print(f"Result: {len(api.bookings)} booking, ${api.charges_usd} charged", 1.2)
    _print("")
    _print("$ ", 0.2)


if __name__ == "__main__":
    main()
