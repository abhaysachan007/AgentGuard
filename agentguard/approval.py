"""Human-in-the-loop approvals for destructive actions.

Plugs into Guard's confirm_hook. An approval is asked ONLY on the first
execution of an intent — a replay returns the stored result and never
re-prompts, which is the whole point of the dedup layer.

Timeouts fail CLOSED: an approval that never arrives means the action does not
run. Never fail-open; an unapproved charge is worse than a missed one.
"""
from __future__ import annotations

import json
import smtplib
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any, Protocol

from agentguard.errors import ApprovalError


def _poll_url(template: str, *, id: str, key: str) -> str:
    # id/key embed the caller-supplied action_type (or a backend-returned id);
    # unencoded they inject path segments or query params into the poll URL.
    quote = urllib.parse.quote
    return template.format(id=quote(str(id), safe=""), key=quote(str(key), safe=""))

PENDING = "pending"
APPROVED = "approved"
DENIED = "denied"
TIMED_OUT = "timed_out"


@dataclass(frozen=True)
class ApprovalRequest:
    action_type: str
    params: Mapping[str, Any]
    key: str = ""
    requested_by: str = ""


@dataclass(frozen=True)
class ApprovalResult:
    state: str
    approver: str = ""
    reason: str = ""
    waited_seconds: float = 0.0

    @property
    def ok(self) -> bool:
        return self.state == APPROVED


class ApprovalBackend(Protocol):
    def request(self, req: ApprovalRequest, *, timeout_seconds: float) -> ApprovalResult: ...


class AutoApprove:
    """Dev/test only. Never ship this for real destructive actions."""

    def __init__(self, *, approve: bool = True) -> None:
        self._approve = approve

    def request(self, req: ApprovalRequest, *, timeout_seconds: float) -> ApprovalResult:
        return ApprovalResult(state=APPROVED if self._approve else DENIED,
                              approver="auto", reason="auto-approval backend")


class CallbackApproval:
    """Wrap any callable — a CLI prompt, a test double, an internal service."""

    def __init__(self, fn: Callable[[ApprovalRequest], bool]) -> None:
        self._fn = fn

    def request(self, req: ApprovalRequest, *, timeout_seconds: float) -> ApprovalResult:
        start = time.monotonic()
        try:
            ok = bool(self._fn(req))
        except Exception as e:
            raise ApprovalError(f"approval callback failed: {e}") from e
        return ApprovalResult(
            state=APPROVED if ok else DENIED, approver="callback",
            waited_seconds=round(time.monotonic() - start, 4),
        )


class WebhookApproval:
    """POST the request, then poll a status URL until approved/denied/timeout.

    Synchronous mode: if the POST itself returns {"state": "approved"}, no poll.
    """

    def __init__(
        self,
        *,
        request_url: str,
        poll_url_template: str = "",
        poll_interval_seconds: float = 2.0,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        self.request_url = request_url
        self.poll_url_template = poll_url_template
        self.poll_interval = poll_interval_seconds
        self.headers = dict(headers or {})

    def _post(self, url: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=body, method="POST",
                                      headers={"Content-Type": "application/json",
                                               **self.headers})
        with urllib.request.urlopen(req, timeout=10) as resp:
            parsed: dict[str, Any] = json.loads(resp.read().decode("utf-8") or "{}")
        return parsed

    def _get(self, url: str) -> dict[str, Any]:
        req = urllib.request.Request(url, method="GET", headers=self.headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            parsed: dict[str, Any] = json.loads(resp.read().decode("utf-8") or "{}")
        return parsed

    def request(self, req: ApprovalRequest, *, timeout_seconds: float) -> ApprovalResult:
        start = time.monotonic()
        try:
            first = self._post(self.request_url, {
                "action_type": req.action_type, "params": dict(req.params),
                "key": req.key, "requested_by": req.requested_by,
            })
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
            raise ApprovalError(f"approval request failed: {e}") from e

        state = str(first.get("state", PENDING))
        if state in (APPROVED, DENIED):
            return ApprovalResult(state=state, approver=str(first.get("approver", "")),
                                  reason=str(first.get("reason", "")),
                                  waited_seconds=round(time.monotonic() - start, 4))

        request_id = str(first.get("id", req.key))
        if not self.poll_url_template:
            raise ApprovalError("backend returned pending but no poll_url_template configured")
        poll_url = _poll_url(self.poll_url_template, id=request_id, key=req.key)

        while time.monotonic() - start < timeout_seconds:
            time.sleep(self.poll_interval)
            try:
                body = self._get(poll_url)
            except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
                raise ApprovalError(f"approval poll failed: {e}") from e
            state = str(body.get("state", PENDING))
            if state in (APPROVED, DENIED):
                return ApprovalResult(state=state, approver=str(body.get("approver", "")),
                                      reason=str(body.get("reason", "")),
                                      waited_seconds=round(time.monotonic() - start, 4))

        return ApprovalResult(state=TIMED_OUT, reason=f"no response in {timeout_seconds}s",
                              waited_seconds=round(time.monotonic() - start, 4))


class SlackApproval(WebhookApproval):
    """Slack via an incoming webhook + your own status endpoint.

    Slack's incoming webhooks are fire-and-forget, so a status endpoint that
    your interactivity handler writes to is required — there is no way to read
    a button click back from the webhook itself.
    """

    def __init__(self, *, webhook_url: str, status_url_template: str,
                 poll_interval_seconds: float = 3.0) -> None:
        super().__init__(request_url=webhook_url,
                          poll_url_template=status_url_template,
                          poll_interval_seconds=poll_interval_seconds)

    def request(self, req: ApprovalRequest, *, timeout_seconds: float) -> ApprovalResult:
        start = time.monotonic()
        summary = ", ".join(f"{k}={v}" for k, v in sorted(req.params.items()))
        try:
            self._post(self.request_url, {
                "text": f"*Approval needed:* `{req.action_type}`\n{summary}\n_key_: `{req.key}`",
            })
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
            raise ApprovalError(f"slack notify failed: {e}") from e

        poll_url = _poll_url(self.poll_url_template, id=req.key, key=req.key)
        while time.monotonic() - start < timeout_seconds:
            time.sleep(self.poll_interval)
            try:
                body = self._get(poll_url)
            except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
                raise ApprovalError(f"slack approval poll failed: {e}") from e
            state = str(body.get("state", PENDING))
            if state in (APPROVED, DENIED):
                return ApprovalResult(state=state, approver=str(body.get("approver", "")),
                                      waited_seconds=round(time.monotonic() - start, 4))
        return ApprovalResult(state=TIMED_OUT, waited_seconds=round(time.monotonic() - start, 4))


class EmailApproval:
    """Email the approver, then poll a status endpoint for their decision.

    Email is one-way, so a status endpoint is required — the same shape as
    SlackApproval. Credentials come from the caller, never from the module.
    """

    def __init__(
        self,
        *,
        smtp_host: str,
        to_addrs: list[str],
        from_addr: str,
        status_url_template: str,
        smtp_port: int = 587,
        username: str = "",
        password: str = "",
        use_tls: bool = True,
        poll_interval_seconds: float = 5.0,
    ) -> None:
        self.smtp_host = smtp_host
        self.smtp_port = smtp_port
        self.to_addrs = list(to_addrs)
        self.from_addr = from_addr
        self.status_url_template = status_url_template
        self.username = username
        self.password = password
        self.use_tls = use_tls
        self.poll_interval = poll_interval_seconds

    def _send(self, req: ApprovalRequest) -> None:
        msg = EmailMessage()
        msg["Subject"] = f"Approval needed: {req.action_type}"
        msg["From"] = self.from_addr
        msg["To"] = ", ".join(self.to_addrs)
        summary = "\n".join(f"  {k}: {v}" for k, v in sorted(req.params.items()))
        msg.set_content(
            f"Action: {req.action_type}\nRequest id: {req.key}\n"
            f"Requested by: {req.requested_by or 'unknown'}\n\nParameters:\n{summary}\n"
        )
        with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=15) as s:
            if self.use_tls:
                s.starttls()
            if self.username:
                s.login(self.username, self.password)
            s.send_message(msg)

    def request(self, req: ApprovalRequest, *, timeout_seconds: float) -> ApprovalResult:
        start = time.monotonic()
        try:
            self._send(req)
        except (smtplib.SMTPException, OSError) as e:
            raise ApprovalError(f"approval email failed: {e}") from e

        poll_url = _poll_url(self.status_url_template, id=req.key, key=req.key)
        while time.monotonic() - start < timeout_seconds:
            time.sleep(self.poll_interval)
            try:
                with urllib.request.urlopen(poll_url, timeout=10) as resp:
                    body = json.loads(resp.read().decode("utf-8") or "{}")
            except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
                raise ApprovalError(f"approval poll failed: {e}") from e
            state = str(body.get("state", PENDING))
            if state in (APPROVED, DENIED):
                return ApprovalResult(state=state, approver=str(body.get("approver", "")),
                                      waited_seconds=round(time.monotonic() - start, 4))
        return ApprovalResult(state=TIMED_OUT, waited_seconds=round(time.monotonic() - start, 4))


def confirm_hook(
    backend: ApprovalBackend,
    *,
    timeout_seconds: float = 300.0,
    requested_by: str = "",
    on_result: Callable[[ApprovalRequest, ApprovalResult], None] | None = None,
) -> Callable[[str, Mapping[str, Any]], bool]:
    """Adapt an ApprovalBackend to Guard(confirm_hook=...). Fails closed.

    Guard does not pass the dedup key to confirm_hook, so a per-request id is
    minted here. Without one, polling backends would poll the same empty id for
    every request and one approval could satisfy a different action.
    """
    def _hook(action_type: str, params: Mapping[str, Any]) -> bool:
        req = ApprovalRequest(
            action_type=action_type,
            params=dict(params),
            key=f"{action_type}-{uuid.uuid4().hex}",
            requested_by=requested_by,
        )
        try:
            result = backend.request(req, timeout_seconds=timeout_seconds)
        except ApprovalError:
            raise
        except Exception as e:
            raise ApprovalError(f"approval backend {type(backend).__name__} failed: {e}") from e
        if on_result:
            on_result(req, result)
        return result.ok
    return _hook
