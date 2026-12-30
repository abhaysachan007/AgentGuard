"""Cross-language key equality: Python and TypeScript must agree byte-for-byte.

Golden vectors live in tests/fixtures/key_vectors.json. The Node side reads the
same file via packages/agentguard-js/test/vectors.test.ts. If either SDK's
canonicalizer drifts, one of these two suites fails.
"""
from __future__ import annotations

import json
from pathlib import Path

from agentguard.fingerprint import fingerprint

VECTORS = Path(__file__).parent / "fixtures" / "key_vectors.json"


def test_golden_vectors_match_recorded_keys():
    data = json.loads(VECTORS.read_text(encoding="utf-8"))
    mismatches = []
    for case in data["cases"]:
        got = fingerprint(
            action_type=case["action_type"],
            resource=case["resource"],
            business_params=case["business_params"],
            scope=case.get("scope", ""),
            dedup_window=case.get("dedup_window", ""),
        )
        if got != case["key"]:
            mismatches.append((case["name"], case["key"], got))
    assert not mismatches, f"key drift: {mismatches}"


def test_equivalent_pairs_hash_identically():
    data = json.loads(VECTORS.read_text(encoding="utf-8"))
    for pair in data["equivalent_pairs"]:
        a = fingerprint(action_type=pair["action_type"], resource=pair["resource"],
                        business_params=pair["a"])
        b = fingerprint(action_type=pair["action_type"], resource=pair["resource"],
                        business_params=pair["b"])
        assert a == b, f"{pair['name']}: {a} != {b}"
