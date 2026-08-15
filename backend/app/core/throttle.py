"""Login throttling and account lockout (finding M10).

Two independent layers:

1. **Per-account lockout**, persisted on the ``users`` row. Five consecutive
   failures lock the account for fifteen minutes. This is durable across
   restarts, which matters because the app runs as a single systemd service.

2. **Per-IP backoff**, held in process memory. This slows a spray across many
   usernames, which the per-account counter alone cannot see.

The per-IP layer is deliberately process-local. WPFleet is a single-operator
tool running one uvicorn process behind the ALB (technical_decisions.md §2), so
a shared store would be complexity without benefit. If the app is ever run with
multiple workers this must move to the database, otherwise each worker keeps its
own counter and the effective limit multiplies by the worker count.
"""

from __future__ import annotations

import asyncio
import time
from typing import Dict, Optional, Tuple

# Per-account lockout policy.
MAX_FAILED_ATTEMPTS: int = 5
LOCKOUT_MINUTES: int = 15

# Per-IP backoff policy.
IP_WINDOW_SECONDS: float = 60.0
IP_FAILURE_THRESHOLD: int = 10
IP_BACKOFF_SECONDS: float = 1.0
IP_MAX_BACKOFF_SECONDS: float = 5.0

# ip -> (failure count, window start monotonic timestamp)
_ip_failures: Dict[str, Tuple[int, float]] = {}


def reset_ip_throttle() -> None:
    """Clear all per-IP counters. Used by tests and by an operator unlock."""
    _ip_failures.clear()


def get_ip_failure_count(ip: Optional[str]) -> int:
    """Return the current failure count for an IP within the active window."""
    if not ip:
        return 0
    entry = _ip_failures.get(ip)
    if entry is None:
        return 0
    count, window_start = entry
    if (time.monotonic() - window_start) > IP_WINDOW_SECONDS:
        # Window expired — the record is stale.
        _ip_failures.pop(ip, None)
        return 0
    return count


def record_ip_failure(ip: Optional[str]) -> int:
    """Record one failed attempt from an IP and return the new count."""
    if not ip:
        return 0
    now = time.monotonic()
    entry = _ip_failures.get(ip)
    if entry is None or (now - entry[1]) > IP_WINDOW_SECONDS:
        _ip_failures[ip] = (1, now)
        return 1
    count, window_start = entry
    _ip_failures[ip] = (count + 1, window_start)
    return count + 1


def clear_ip_failures(ip: Optional[str]) -> None:
    """Clear the counter for an IP after a successful authentication."""
    if ip:
        _ip_failures.pop(ip, None)


def ip_backoff_seconds(failure_count: int) -> float:
    """Return how long to delay a response given an IP's failure count.

    Zero below the threshold; then linear growth, capped, so a spray is slowed
    without giving an attacker a way to tie up the event loop indefinitely.
    """
    if failure_count <= IP_FAILURE_THRESHOLD:
        return 0.0
    over = failure_count - IP_FAILURE_THRESHOLD
    return min(IP_BACKOFF_SECONDS * over, IP_MAX_BACKOFF_SECONDS)


async def apply_ip_backoff(ip: Optional[str]) -> float:
    """Sleep for this IP's current backoff. Returns the seconds slept."""
    delay = ip_backoff_seconds(get_ip_failure_count(ip))
    if delay > 0:
        await asyncio.sleep(delay)
    return delay
