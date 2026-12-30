"""Generic: guard any framework's tool object, or a plain callable.

`wrap_callable_tool` is the fallback when no dedicated adapter exists: give it
the attribute order your framework uses, or hand it a bare callable.
"""
from __future__ import annotations

from agentguard import Guard
from agentguard.adapters.generic import wrap_callable_tool
from agentguard.stores.memory import MemoryStore

invites: list[str] = []


def create_event(title, start, attendee):
    invites.append(attendee)
    return {"event_id": f"ev_{len(invites)}"}


create_event("Design review", "2027-03-01T10:00:00Z", "ada@example.com")
create_event("DESIGN REVIEW", "2027-03-01T10:00:00Z", "Ada@Example.com")
before = len(invites)

invites.clear()
guarded = wrap_callable_tool(
    create_event,
    guard=Guard(store=MemoryStore()),
    action_type="create_calendar_event",
    resource="gcal.events",
    extract_params=lambda t, s, a: {"title": t, "start": s, "attendees": [a]},
)
guarded("Design review", "2027-03-01T10:00:00Z", "ada@example.com")
guarded("DESIGN REVIEW", "2027-03-01T10:00:00Z", "Ada@Example.com")
after = len(invites)

print("Generic / create_calendar_event - same invite, title and email recased")
print(f"  before (no guard): {before} invites created")
print(f"  after  (guarded):  {after} invite created")
assert (before, after) == (2, 1)
