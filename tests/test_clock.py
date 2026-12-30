"""Clock-skew check: offline-safe, never fail-closed by default."""
from __future__ import annotations

import pytest

from agentguard.clock import ClockSkewWarning, check_clock_skew, measure_skew


def test_unreachable_ntp_warns_by_default():
    # Use obviously bogus servers so no response arrives.
    with pytest.warns(ClockSkewWarning):
        drift = check_clock_skew(servers=["127.255.255.254"], timeout=0.2)
    assert drift is None


def test_unreachable_ntp_raises_when_strict():
    with pytest.raises(RuntimeError, match="NTP"):
        check_clock_skew(servers=["127.255.255.254"], timeout=0.2, raise_on_error=True)


def test_measure_skew_returns_none_on_failure():
    assert measure_skew(servers=["127.255.255.254"], timeout=0.2) is None
