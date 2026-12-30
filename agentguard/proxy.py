"""HTTP proxy shim.

Starts a tiny WSGI app that forwards requests to a target URL while honoring
an ``Idempotency-Key`` header. If the caller doesn't send one, we build it
from the method + URL + body (the client is expected to supply one; this is
the fallback). Run as:

    python -m agentguard.proxy --target https://api.stripe.com --port 8787
"""
from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from agentguard.cloud.remote_store import _NoRedirect
from agentguard.guard import Guard
from agentguard.store import SQLiteStore


def _handler_factory(target: str, guard: Guard) -> type[BaseHTTPRequestHandler]:
    # Refusing redirects keeps the proxy pinned to the configured upstream. A
    # malicious or compromised upstream that answers 3xx could otherwise steer
    # it to an internal address (cloud metadata, a localhost admin port) and
    # have the response relayed back to the caller — SSRF. A refused redirect
    # surfaces to the caller as the 3xx itself, which is transparent and safe.
    opener = urllib.request.build_opener(_NoRedirect)

    class ProxyHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:  # quiet
            pass

        def _dispatch(self, method: str) -> None:
            length = int(self.headers.get("Content-Length", "0") or 0)
            body = self.rfile.read(length) if length else b""
            idem = self.headers.get("Idempotency-Key")

            params: dict[str, Any] = {"method": method, "url": self.path}
            try:
                params["body"] = json.loads(body) if body else {}
            except json.JSONDecodeError:
                params["body"] = body.decode("utf-8", errors="replace")

            if idem:
                params["_client_key"] = idem

            def _forward() -> Any:
                req = urllib.request.Request(target + self.path, data=body, method=method)
                # Idempotency-Key is forwarded so the upstream's own dedup still
                # catches a duplicate if our record is ever lost. Two layers, not one.
                for h in ("Content-Type", "Authorization", "Accept", "Idempotency-Key"):
                    if h in self.headers:
                        req.add_header(h, self.headers[h])
                try:
                    with opener.open(req, timeout=30) as resp:
                        payload = resp.read()
                        return {"status": resp.status, "body": payload.decode("utf-8", errors="replace")}
                except urllib.error.HTTPError as e:
                    # _NoRedirect turns a 3xx into HTTPError, so the caller sees
                    # the redirect itself instead of the proxy chasing it.
                    return {"status": e.code, "body": e.read().decode("utf-8", errors="replace")}

            result = guard.run(
                action_type="http_request",
                resource=f"{method} {self.path}",
                business_params=params,
                fn=_forward,
            )
            self.send_response(result["status"])
            self.send_header("Content-Type", "application/json")
            body_out = result["body"].encode("utf-8")
            self.send_header("Content-Length", str(len(body_out)))
            self.end_headers()
            self.wfile.write(body_out)

        def do_GET(self) -> None:    self._dispatch("GET")
        def do_POST(self) -> None:   self._dispatch("POST")
        def do_PUT(self) -> None:    self._dispatch("PUT")
        def do_DELETE(self) -> None: self._dispatch("DELETE")
        def do_PATCH(self) -> None:  self._dispatch("PATCH")
    return ProxyHandler


def serve(*, target: str, port: int, db_path: str) -> None:
    guard = Guard(store=SQLiteStore(db_path))
    httpd = ThreadingHTTPServer(("127.0.0.1", port), _handler_factory(target, guard))
    print(f"AgentGuard proxy → {target} on http://127.0.0.1:{port} (store={db_path})")
    httpd.serve_forever()


def main() -> None:
    import agentguard.canonicalizers  # noqa: F401 — register http_request canon
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", required=True, help="Upstream base URL")
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--db", default="agentguard-proxy.db")
    args = ap.parse_args()
    serve(target=args.target, port=args.port, db_path=args.db)


if __name__ == "__main__":
    main()
