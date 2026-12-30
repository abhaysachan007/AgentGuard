"""Drive the real Webhook/Slack poll and timeout loops against a local server."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from agentguard.approval import (
    APPROVED,
    DENIED,
    TIMED_OUT,
    ApprovalRequest,
    SlackApproval,
    WebhookApproval,
    confirm_hook,
)
from agentguard.errors import ApprovalError

_STATE: dict[str, str] = {}


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _json(self, code, body):
        blob = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(blob)))
        self.end_headers()
        self.wfile.write(blob)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))
        if self.path == "/sync-approve":
            return self._json(200, {"state": APPROVED, "approver": "pat"})
        if self.path == "/sync-deny":
            return self._json(200, {"state": DENIED, "reason": "too big"})
        if self.path == "/slack":
            return self._json(200, {"ok": True})
        return self._json(200, {"state": "pending", "id": "req-1"})

    def do_GET(self):
        rid = self.path.rsplit("/", 1)[-1]
        return self._json(200, {"state": _STATE.get(rid, "pending"), "approver": "pat"})


@pytest.fixture(scope="module")
def server():
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def _req(key="req-1"):
    return ApprovalRequest(action_type="charge_card",
                           params={"recipient": "acme", "amount": 10}, key=key)


def test_synchronous_approve(server):
    b = WebhookApproval(request_url=f"{server}/sync-approve")
    assert b.request(_req(), timeout_seconds=5).state == APPROVED


def test_synchronous_deny(server):
    b = WebhookApproval(request_url=f"{server}/sync-deny")
    r = b.request(_req(), timeout_seconds=5)
    assert r.state == DENIED and r.reason == "too big"


def test_polling_until_approved(server):
    _STATE["poll-ok"] = "pending"
    b = WebhookApproval(request_url=f"{server}/async",
                        poll_url_template=f"{server}/status/poll-ok",
                        poll_interval_seconds=0.05)
    threading.Timer(0.2, lambda: _STATE.update({"poll-ok": APPROVED})).start()
    assert b.request(_req("poll-ok"), timeout_seconds=5).state == APPROVED


def test_polling_times_out_and_fails_closed(server):
    _STATE["never"] = "pending"
    b = WebhookApproval(request_url=f"{server}/async",
                        poll_url_template=f"{server}/status/never",
                        poll_interval_seconds=0.05)
    r = b.request(_req("never"), timeout_seconds=0.4)
    assert r.state == TIMED_OUT and not r.ok


def test_pending_without_poll_url_is_a_config_error(server):
    b = WebhookApproval(request_url=f"{server}/async")
    with pytest.raises(ApprovalError, match="no poll_url_template"):
        b.request(_req(), timeout_seconds=1)


def test_unreachable_backend_raises_not_approves():
    b = WebhookApproval(request_url="http://127.0.0.1:9/none")
    with pytest.raises(ApprovalError, match="approval request failed"):
        b.request(_req(), timeout_seconds=1)


def test_slack_backend_polls_status_endpoint(server):
    _STATE["slack-1"] = "pending"
    b = SlackApproval(webhook_url=f"{server}/slack",
                      status_url_template=f"{server}/status/slack-1",
                      poll_interval_seconds=0.05)
    threading.Timer(0.15, lambda: _STATE.update({"slack-1": APPROVED})).start()
    assert b.request(_req("slack-1"), timeout_seconds=5).state == APPROVED


def test_confirm_hook_mints_a_unique_request_id(server):
    seen = []

    class _Capture:
        def request(self, req, *, timeout_seconds):
            seen.append(req.key)
            from agentguard.approval import ApprovalResult
            return ApprovalResult(state=APPROVED)

    hook = confirm_hook(_Capture())
    hook("charge_card", {"a": 1})
    hook("charge_card", {"a": 1})
    assert all(seen), "request id must never be empty"
    assert seen[0] != seen[1], "each approval needs its own id"
