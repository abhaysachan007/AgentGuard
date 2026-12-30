"""Opt-in semantic matching. OFF by default, and it never blocks on its own.

Deterministic fingerprinting stays the default and the only thing that can
block. The semantic layer only ever produces a REVIEW state: "these two look
like the same intent, a human should decide". A false block is the loudest
failure this project has, so a similarity score never gets to cause one.

    matcher = SemanticMatcher(embed_fn=my_embedder, threshold=0.93)
    verdict = matcher.check(action_type="send_email", text="Email Bob the Q3 deck",
                            candidates=[("key1", "Send Bob the Q3 deck")])
    verdict.state  # "review" | "distinct"
"""
from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

EmbedFn = Callable[[str], Sequence[float]]

REVIEW = "review"
DISTINCT = "distinct"


@dataclass(frozen=True)
class Match:
    key: str
    text: str
    score: float


@dataclass(frozen=True)
class Verdict:
    """Never 'blocked'. Semantic similarity only ever asks for review."""
    state: str
    matches: tuple[Match, ...] = field(default_factory=tuple)
    threshold: float = 0.0

    @property
    def needs_review(self) -> bool:
        return self.state == REVIEW

    @property
    def best(self) -> Match | None:
        return self.matches[0] if self.matches else None


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) != len(b):
        raise ValueError(f"embedding dim mismatch: {len(a)} vs {len(b)}")
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


class SemanticMatcher:
    """Embedding-similarity review layer. Caches embeddings by exact text."""

    def __init__(
        self,
        *,
        embed_fn: EmbedFn,
        threshold: float = 0.95,
        max_matches: int = 5,
        cache: bool = True,
    ) -> None:
        if not 0.0 < threshold <= 1.0:
            raise ValueError("threshold must be in (0, 1]")
        self._embed = embed_fn
        self.threshold = threshold
        self.max_matches = max_matches
        self._cache: dict[str, Sequence[float]] = {}
        self._use_cache = cache

    def embed(self, text: str) -> Sequence[float]:
        if self._use_cache and text in self._cache:
            return self._cache[text]
        vec = self._embed(text)
        if self._use_cache:
            self._cache[text] = vec
        return vec

    def check(
        self,
        *,
        action_type: str,
        text: str,
        candidates: Iterable[tuple[str, str]],
    ) -> Verdict:
        """candidates: (dedup_key, descriptive_text) of recent same-type actions."""
        target = self.embed(text)
        scored: list[Match] = []
        for key, cand_text in candidates:
            score = cosine(target, self.embed(cand_text))
            if score >= self.threshold:
                scored.append(Match(key=key, text=cand_text, score=score))
        scored.sort(key=lambda m: m.score, reverse=True)
        scored = scored[: self.max_matches]
        return Verdict(
            state=REVIEW if scored else DISTINCT,
            matches=tuple(scored),
            threshold=self.threshold,
        )


def semantic_review_hook(
    matcher: SemanticMatcher,
    *,
    describe: Callable[[str, dict[str, Any]], str],
    recent: Callable[[str], Iterable[tuple[str, str]]],
    on_review: Callable[[str, Verdict], None],
) -> Callable[[str, dict[str, Any]], None]:
    """Audit-hook shaped: observe executions and flag look-alikes for review.

    Wired as an audit hook, not a gate — by the time it runs the action has
    already been decided deterministically, so it can never block.
    """
    def _hook(event: str, payload: dict[str, Any]) -> None:
        if event != "executed":
            return
        action_type = str(payload.get("action_type", ""))
        text = describe(action_type, payload)
        verdict = matcher.check(action_type=action_type, text=text,
                                 candidates=recent(action_type))
        if verdict.needs_review:
            on_review(action_type, verdict)
    return _hook
