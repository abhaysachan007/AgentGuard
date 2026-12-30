"""Semantic Kernel: guard a KernelFunction so a duplicate SMS is sent once.

semantic-kernel is not installed here, so `_StubFunction` stands in for the
KernelFunction contract the adapter touches (`_function`).
"""
from __future__ import annotations

from agentguard import Guard
from agentguard.adapters.semantic_kernel import guarded_kernel_function
from agentguard.stores.memory import MemoryStore


class _StubFunction:
    def __init__(self, fn):
        self._function = fn


texts: list[str] = []


def send_sms(to, body):
    texts.append(to)
    return {"sid": f"SM{len(texts)}"}


plain = _StubFunction(send_sms)
plain._function("+1 (555) 010-9999", "Your code is 4821")
plain._function("+15550109999", "Your code is 4821")   # same text, reformatted
before = len(texts)

texts.clear()
fn = _StubFunction(send_sms)
guarded_kernel_function(
    guard=Guard(store=MemoryStore()),
    action_type="send_sms",
    resource="twilio.messages",
    extract_params=lambda to, body: {"to": to, "body": body},
)(fn)
fn._function("+1 (555) 010-9999", "Your code is 4821")
fn._function("+15550109999", "Your code is 4821")
after = len(texts)

print("Semantic Kernel / send_sms - same text, number reformatted on the retry")
print(f"  before (no guard): {before} messages sent")
print(f"  after  (guarded):  {after} message sent")
assert (before, after) == (2, 1)
