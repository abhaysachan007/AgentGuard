"""Haystack: guard a Tool so a duplicate Slack post is sent once.

haystack-ai is not installed here, so `_StubTool` stands in for the Tool
contract the adapter touches (`function`).
"""
from __future__ import annotations

from agentguard import Guard
from agentguard.adapters.haystack import guarded_haystack_tool
from agentguard.stores.memory import MemoryStore


class _StubTool:
    def __init__(self, fn):
        self.function = fn


posts: list[str] = []


def post(channel, text):
    posts.append(channel)
    return {"ts": f"17000000.{len(posts)}"}


plain = _StubTool(post)
plain.function("#alerts", "Deploy finished")
plain.function("alerts", "  Deploy   finished ")   # same post, respaced
before = len(posts)

posts.clear()
tool = _StubTool(post)
guarded_haystack_tool(
    guard=Guard(store=MemoryStore()),
    action_type="send_slack",
    resource="slack.chat",
    extract_params=lambda ch, text: {"channel": ch, "text": text},
)(tool)
tool.function("#alerts", "Deploy finished")
tool.function("alerts", "  Deploy   finished ")
after = len(posts)

print("Haystack / send_slack - same post, channel and spacing differ")
print(f"  before (no guard): {before} messages posted")
print(f"  after  (guarded):  {after} message posted")
assert (before, after) == (2, 1)
