"""Regenerate README benchmark table from benchmarks/results.json."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "benchmarks" / "results.json"
README = ROOT / "README.md"

START = "<!-- BENCH:BEGIN -->"
END = "<!-- BENCH:END -->"


def render(results):
    rows = ["| Backend | throughput | p50 | p99 | p99.9 |", "|---|---|---|---|---|"]
    for r in results["results"]:
        rows.append(
            f"| {r['backend']} | {r['throughput_rps']} rps | "
            f"{r['p50_us']} μs | {r['p99_us']} μs | {r['p999_us']} μs |"
        )
    return "\n".join(rows)


def main():
    if not RESULTS.exists():
        print(f"Run python benchmarks/bench_throughput.py first — {RESULTS} missing")
        return
    data = json.loads(RESULTS.read_text())
    table = render(data)
    readme = README.read_text(encoding="utf-8")
    if START in readme and END in readme:
        new = re.sub(
            re.escape(START) + r".*?" + re.escape(END),
            f"{START}\n{table}\n{END}",
            readme, flags=re.DOTALL,
        )
        README.write_text(new, encoding="utf-8")
        print(f"README updated with {len(data['results'])} backend rows")
    else:
        print(f"Add {START}/{END} markers to README.md first")


if __name__ == "__main__":
    main()
