"""charge_card GIF script — matches docs/launch/gif-script.md.

Paced for terminal recording. Run with PYTHONPATH=.
"""
from __future__ import annotations

import time

from agentguard import Guard, SQLiteStore


def _print(msg: str, pause: float = 0.5) -> None:
    print(msg, flush=True)
    time.sleep(pause)


class Stripe:
    def __init__(self):
        self.charges = []

    def charge(self, *, recipient, amount, currency):
        self.charges.append((recipient, amount, currency))
        return {"id": f"ch_{len(self.charges):04d}", "status": "completed"}


def main():
    _print("AgentGuard — charge_card demo", 0.8)
    _print("", 0.2)

    _print("  --- WITHOUT AgentGuard ---", 0.4)
    api = Stripe()
    _print("  Agent A: charge_card(Ada, $500)")
    api.charge(recipient="Ada", amount=500, currency="USD")
    _print(f"    -> charge {api.charges and 'ch_0001'} completed")
    _print("    !! network dropped the ack !!", 1.0)
    _print("  Agent B retries: charge_card(ADA, $500)")
    api.charge(recipient="ADA", amount=500, currency="usd")
    _print("    -> charge ch_0002 completed", 0.8)
    _print(f"  Result: {len(api.charges)} charges, ${sum(c[1] for c in api.charges)}", 1.0)
    _print("")

    _print("  --- WITH AgentGuard ---", 0.4)
    api = Stripe()
    guard = Guard(store=SQLiteStore(":memory:"))

    def _safe(params):
        return guard.run(
            action_type="charge_card", resource="stripe.charge",
            business_params=params,
            fn=lambda: api.charge(
                recipient=params["recipient"],
                amount=params["amount"],
                currency=params["currency"],
            ),
        )

    _print("  Agent A: charge_card(Ada, $500)")
    _safe({"recipient": "Ada", "amount": 500, "currency": "USD", "request_id": "req_a"})
    _print("    -> charge ch_0001 completed")
    _print("    !! network dropped the ack !!", 1.0)
    _print("  Agent B retries: charge_card(ADA, $500)")
    _safe({"recipient": "ADA", "amount": 500, "currency": "usd", "request_id": "req_b"})
    _print("    -> replayed ch_0001 (no second charge)", 0.8)
    _print(f"  Result: {len(api.charges)} charge, ${sum(c[1] for c in api.charges)}", 1.2)
    _print("")


if __name__ == "__main__":
    main()
