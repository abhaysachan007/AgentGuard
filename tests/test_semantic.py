"""Semantic matcher: review-only, never blocks."""
from __future__ import annotations

import zlib

import pytest

from agentguard.semantic import DISTINCT, REVIEW, SemanticMatcher, cosine


def _embed(text: str) -> list[float]:
    # crc32, not hash(): PYTHONHASHSEED is random per process, so hash() would
    # make these assertions flaky between runs.
    dim = 128
    v = [0.0] * dim
    for tok in text.lower().split():
        v[zlib.crc32(tok.encode("utf-8")) % dim] += 1.0
    return v


def test_identical_text_is_flagged_for_review():
    m = SemanticMatcher(embed_fn=_embed, threshold=0.95)
    v = m.check(action_type="send_email", text="send bob the deck",
                candidates=[("k1", "send bob the deck")])
    assert v.state == REVIEW
    assert v.best is not None and v.best.score == pytest.approx(1.0)


def test_unrelated_text_is_distinct():
    m = SemanticMatcher(embed_fn=_embed, threshold=0.95)
    v = m.check(action_type="send_email", text="send bob the deck",
                candidates=[("k1", "delete the production database")])
    assert v.state == DISTINCT


def test_verdict_can_never_be_blocked():
    m = SemanticMatcher(embed_fn=_embed, threshold=0.5)
    for cand in ["send bob the deck", "something else entirely", ""]:
        v = m.check(action_type="x", text="send bob the deck", candidates=[("k", cand)])
        assert v.state in (REVIEW, DISTINCT), "semantic layer must never block"


def test_invalid_threshold_rejected():
    for bad in (0.0, -0.1, 1.5):
        with pytest.raises(ValueError, match="threshold"):
            SemanticMatcher(embed_fn=_embed, threshold=bad)


def test_cosine_rejects_dim_mismatch():
    with pytest.raises(ValueError, match="dim mismatch"):
        cosine([1.0, 2.0], [1.0])


def test_zero_vector_scores_zero_not_nan():
    assert cosine([0.0, 0.0], [1.0, 1.0]) == 0.0


def test_embedding_cache_avoids_recompute():
    calls = {"n": 0}

    def counting(text):
        calls["n"] += 1
        return _embed(text)

    m = SemanticMatcher(embed_fn=counting, threshold=0.9)
    m.check(action_type="x", text="a b c", candidates=[("k", "d e f")])
    assert calls["n"] == 2
    m.check(action_type="x", text="a b c", candidates=[("k", "d e f")])
    assert calls["n"] == 2, "second check should be served entirely from cache"


def test_eval_harness_runs_and_reports_both_metrics():
    from benchmarks.eval_semantic import evaluate
    rows = evaluate(thresholds=(0.9, 0.95))
    assert len(rows) == 2
    for r in rows:
        assert 0.0 <= r["precision"] <= 1.0
        assert 0.0 <= r["recall"] <= 1.0
        assert "counterfactual_false_block_rate" in r
