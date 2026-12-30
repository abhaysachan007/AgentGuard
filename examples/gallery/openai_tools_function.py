"""OpenAI function calling: guard the dispatched Python callable.

No stub framework needed - the adapter decorates a plain callable, which is
exactly what a tool-call dispatcher invokes.
"""
from __future__ import annotations

from agentguard import Guard
from agentguard.adapters.openai_tools import guarded
from agentguard.stores.memory import MemoryStore

bookings: list[dict] = []


def book_flight(args):
    bookings.append(args)
    return {"pnr": f"BK-{len(bookings):04d}"}


call_1 = {"passenger": "Ada", "from": "LHR", "to": "JFK", "date": "2027-01-15"}
call_2 = {"passenger": "ADA", "from": "lhr", "to": "jfk", "date": "2027-01-15",
          "request_id": "retry-2"}

book_flight(call_1)
book_flight(call_2)   # model re-emitted the tool call after a dropped response
before = len(bookings)

bookings.clear()
guarded_book = guarded(
    guard=Guard(store=MemoryStore()),
    action_type="book_flight",
    resource="airline.book",
    extract_params=lambda args: args,
)(book_flight)
guarded_book(call_1)
guarded_book(call_2)
after = len(bookings)

print("OpenAI tools / book_flight - tool call re-emitted after a dropped response")
print(f"  before (no guard): {before} flights booked")
print(f"  after  (guarded):  {after} flight booked")
assert (before, after) == (2, 1)
