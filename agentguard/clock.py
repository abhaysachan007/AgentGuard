"""Clock-skew detection — optional, off by default.

In a distributed deploy, two workers with skewed clocks can disagree about
whether a TTL has expired. That's rare on a single machine but real across
pods. This module offers one opt-in call that queries a few NTP servers and
warns if the local clock is drifted beyond a threshold.

Usage:
    from agentguard.clock import check_clock_skew
    check_clock_skew(max_drift_seconds=1.0)  # raises or warns

Pure stdlib — uses the NTP protocol over UDP. No external deps.
"""
from __future__ import annotations

import socket
import struct
import time
import warnings
from collections.abc import Iterable

_NTP_SERVERS = (
    "pool.ntp.org",
    "time.google.com",
    "time.cloudflare.com",
)

_NTP_EPOCH_OFFSET = 2208988800  # seconds between 1900-01-01 and 1970-01-01


class ClockSkewWarning(UserWarning):
    """Local clock differs from NTP by more than the configured threshold."""


def _query_ntp(host: str, timeout: float = 2.0) -> float:
    """Returns NTP server time as unix seconds, or raises."""
    data = b"\x1b" + 47 * b"\0"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.sendto(data, (host, 123))
        reply, _ = sock.recvfrom(1024)
    seconds_since_1900 = int(struct.unpack("!12I", reply)[10])
    return float(seconds_since_1900 - _NTP_EPOCH_OFFSET)


def measure_skew(servers: Iterable[str] = _NTP_SERVERS, timeout: float = 2.0) -> float | None:
    """Returns median (local - ntp) in seconds, or None if no server responded.

    Positive: local clock is ahead. Negative: local clock is behind.
    """
    drifts: list[float] = []
    for host in servers:
        try:
            ntp_time = _query_ntp(host, timeout=timeout)
            local_time = time.time()
            drifts.append(local_time - ntp_time)
        except (TimeoutError, OSError):
            continue
    if not drifts:
        return None
    drifts.sort()
    return drifts[len(drifts) // 2]


def check_clock_skew(
    max_drift_seconds: float = 1.0,
    *,
    raise_on_error: bool = False,
    servers: Iterable[str] = _NTP_SERVERS,
    timeout: float = 2.0,
) -> float | None:
    """Query NTP and warn/raise if |drift| > max_drift_seconds.

    Returns the measured drift in seconds. None if NTP was unreachable
    (no network, blocked UDP 123). Unreachable NTP is NOT an error by
    default — AgentGuard must not fail-closed when a user's network can't
    reach NTP. Pass raise_on_error=True to make it strict.
    """
    drift = measure_skew(servers=servers, timeout=timeout)
    if drift is None:
        msg = "Could not reach any NTP server to measure clock skew."
        if raise_on_error:
            raise RuntimeError(msg)
        warnings.warn(msg, ClockSkewWarning, stacklevel=2)
        return None
    if abs(drift) > max_drift_seconds:
        msg = (
            f"Local clock differs from NTP by {drift:.3f}s "
            f"(> {max_drift_seconds}s). "
            f"TTL semantics may disagree across workers."
        )
        if raise_on_error:
            raise RuntimeError(msg)
        warnings.warn(msg, ClockSkewWarning, stacklevel=2)
    return drift
