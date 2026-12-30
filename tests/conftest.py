"""Shared fixtures. The registry snapshot matters: policies register global
canonicalizers, and without restoring them one test's policy leaks into the
rest of the session."""
from __future__ import annotations

import sys

import pytest

import agentguard.fingerprint  # noqa: F401  — ensure the module is imported

# agentguard/__init__.py does `from agentguard.fingerprint import fingerprint`,
# which rebinds the ATTRIBUTE agentguard.fingerprint to the function. Only
# sys.modules still holds the module itself.
fp = sys.modules["agentguard.fingerprint"]


@pytest.fixture(autouse=True)
def _restore_canonicalizers():
    """Autouse: no test may leave the global registry altered."""
    saved = dict(fp._CANONICALIZERS)
    yield
    fp._CANONICALIZERS.clear()
    fp._CANONICALIZERS.update(saved)
