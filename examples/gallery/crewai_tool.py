"""CrewAI: guard a crew tool so a re-dispatched email is sent once.

crewai is not installed here, so `_StubTool` stands in for the CrewAI tool
contract the adapter touches (`_run`).
"""
from __future__ import annotations

from agentguard import Guard
from agentguard.adapters.crewai import guarded_crewai_tool
from agentguard.stores.memory import MemoryStore


class _StubTool:
    def __init__(self, fn):
        self._run = fn


sent: list[str] = []


def send_email(to, subject, body):
    sent.append(to)
    return {"message_id": f"msg_{len(sent)}"}


plain = _StubTool(send_email)
plain._run("A.B@Gmail.com", "Q3 Deck", "attached")
plain._run("a.b@gmail.com", "  Q3   Deck ", "attached")   # same mail, retyped
before = len(sent)

sent.clear()
tool = _StubTool(send_email)
guarded_crewai_tool(
    guard=Guard(store=MemoryStore()),
    action_type="send_email",
    resource="smtp.send",
    extract_params=lambda to, subject, body: {
        "to": to, "subject": subject, "body": body,
    },
)(tool)
tool._run("A.B@Gmail.com", "Q3 Deck", "attached")
tool._run("a.b@gmail.com", "  Q3   Deck ", "attached")
after = len(sent)

print("CrewAI / send_email - same mail, retyped address and subject")
print(f"  before (no guard): {before} emails sent")
print(f"  after  (guarded):  {after} email sent")
assert (before, after) == (2, 1)
