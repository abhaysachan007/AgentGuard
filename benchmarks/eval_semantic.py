"""Evaluation harness for the semantic matcher.

Reports precision / recall / false-block-rate per threshold so a threshold is
chosen from data, not vibes. Writes benchmarks/semantic_eval.json.

False-block rate here is counterfactual: it is what the rate WOULD be if the
semantic layer were allowed to block. It never is — see agentguard/semantic.py.
"""
from __future__ import annotations

import json
import zlib
from pathlib import Path

from agentguard.semantic import SemanticMatcher

# (text_a, text_b, same_intent)
PAIRS: list[tuple[str, str, bool]] = [
    ("Email Bob the Q3 deck", "Send Bob the Q3 deck", True),
    ("Charge $50 to Acme Corp", "Bill Acme Corp fifty dollars", True),
    ("Book LHR to JFK on Jan 15", "Reserve a flight London Heathrow to New York JFK Jan 15", True),
    ("Cancel order 1234", "Cancel order #1234", True),
    ("Refund invoice 99", "Refund invoice 99 to the customer", True),
    ("Email Bob the Q3 deck", "Email Alice the Q3 deck", False),
    ("Charge $50 to Acme Corp", "Charge $500 to Acme Corp", False),
    ("Book LHR to JFK on Jan 15", "Book LHR to JFK on Feb 15", False),
    ("Cancel order 1234", "Cancel order 4321", False),
    ("Refund invoice 99", "Refund invoice 98", False),
    ("Send the invoice", "Delete the invoice", False),
    ("Approve the PR", "Close the PR", False),
]


def _bag_embed(text: str) -> list[float]:
    """Deterministic hashing embedder — no network, no API key, no fabrication.

    crc32, not hash(): PYTHONHASHSEED is random per process, so hash() would
    make these numbers differ between runs and the eval unreproducible.

    This is a STAND-IN so the harness runs anywhere. Real numbers require a real
    embedding model; swap embed_fn and rerun. Do not quote these scores as
    AgentGuard's semantic accuracy.
    """
    dim = 256
    vec = [0.0] * dim
    for tok in text.lower().replace("#", "").replace("$", "").split():
        vec[zlib.crc32(tok.encode("utf-8")) % dim] += 1.0
    return vec


def evaluate(embed_fn=_bag_embed, thresholds=(0.80, 0.85, 0.90, 0.93, 0.95, 0.98)):
    rows = []
    for th in thresholds:
        m = SemanticMatcher(embed_fn=embed_fn, threshold=th)
        tp = fp = tn = fn = 0
        for a, b, same in PAIRS:
            flagged = m.check(action_type="x", text=a, candidates=[("k", b)]).needs_review
            if same and flagged: tp += 1
            elif same and not flagged: fn += 1
            elif not same and flagged: fp += 1
            else: tn += 1
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        rows.append({
            "threshold": th, "tp": tp, "fp": fp, "tn": tn, "fn": fn,
            "precision": round(precision, 4), "recall": round(recall, 4),
            "counterfactual_false_block_rate": round(fp / len(PAIRS), 4),
        })
    return rows


def main():
    rows = evaluate()
    out = Path(__file__).parent / "semantic_eval.json"
    out.write_text(json.dumps({
        "schema": 1,
        "embedder": "hashing_bag_of_words_stand_in",
        "warning": "Stand-in embedder. Not a claim about real-model accuracy.",
        "pairs": len(PAIRS),
        "rows": rows,
    }, indent=2))
    print(out)
    print(f"{'thr':>6} {'prec':>6} {'rec':>6} {'cf_fb':>7}")
    for r in rows:
        print(f"{r['threshold']:>6} {r['precision']:>6} {r['recall']:>6} "
              f"{r['counterfactual_false_block_rate']:>7}")


if __name__ == "__main__":
    main()
