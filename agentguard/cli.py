"""agentguard CLI. `agentguard verify <trail.jsonl>` checks an audit chain."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from agentguard.audit_v1 import read_entries, verify_chain


def _cmd_verify(args: argparse.Namespace) -> int:
    path = Path(args.path)
    if not path.exists():
        print(f"no such trail: {path}", file=sys.stderr)
        return 2
    report = verify_chain(path)
    if args.json:
        print(json.dumps({
            "ok": report.ok, "entries": report.entries,
            "broken_at": report.broken_at, "reason": report.reason,
        }, indent=2))
    else:
        print(report)
    return 0 if report.ok else 1


def _cmd_show(args: argparse.Namespace) -> int:
    path = Path(args.path)
    if not path.exists():
        print(f"no such trail: {path}", file=sys.stderr)
        return 2
    for entry in read_entries(path):
        if args.action_type and entry.get("action_type") != args.action_type:
            continue
        print(f"{entry['seq']:>6}  {entry['event']:<14} {entry['action_type']:<22} "
              f"{entry['key'][:16]}  {entry['entry_hash'][:12]}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agentguard",
                                      description="AgentGuard audit tools")
    sub = parser.add_subparsers(dest="command", required=True)

    v = sub.add_parser("verify", help="verify an audit trail's hash chain")
    v.add_argument("path", help="path to the .jsonl trail")
    v.add_argument("--json", action="store_true", help="machine-readable output")
    v.set_defaults(func=_cmd_verify)

    s = sub.add_parser("show", help="list entries in an audit trail")
    s.add_argument("path", help="path to the .jsonl trail")
    s.add_argument("--action-type", default="", help="filter by action type")
    s.set_defaults(func=_cmd_show)

    args = parser.parse_args(argv)
    result: int = args.func(args)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
