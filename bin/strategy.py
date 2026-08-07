#!/usr/bin/env python3
"""The strategy. THIS FILE IS REWRITTEN BY THE SYSTEM.

Everything else has a reason to stay as it is. This does not — it is the thing
being searched for, and the improvement loop replaces it whenever a candidate
beats the incumbent on data the candidate was never fitted to.

The contract it must keep:

    signal(bars, spec) -> -1 | 0 | 1

`bars` is oldest-first OHLCV dicts up to and including the current bar. The
return is the position to hold: short, flat, long.

The one rule a rewrite must not break: only read `bars`. Anything else — the
clock, a file, the network — makes the backtest measure something the live
system will not reproduce, and the difference will look like alpha.

The starting strategy below is deliberately a poor one. It exists so the
pipeline has something to beat, and a baseline that already worked would let
the loop declare success without having improved anything.
"""


def signal(bars, spec):
    """Momentum: hold long while the fast mean is above the slow one."""
    fast_n = int(spec.get("fast", 12))
    slow_n = int(spec.get("slow", 48))
    if len(bars) < slow_n:
        return 0
    closes = [b["c"] for b in bars]
    fast = sum(closes[-fast_n:]) / fast_n
    slow = sum(closes[-slow_n:]) / slow_n
    if fast > slow:
        return 1
    if fast < slow:
        return -1
    return 0
