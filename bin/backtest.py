#!/usr/bin/env python3
"""Backtest one strategy specification, honestly.

    python3 bin/backtest.py state/candidate.json --window in-sample

The system rewrites this file. What it must not rewrite away is the honesty,
so the three ways a backtest lies are handled here explicitly and named:

  1. LOOKAHEAD. A signal computed from bar i may only be acted on at bar i+1's
     open. Using bar i's close to decide a trade at bar i's close is the most
     common bug in backtesting and it produces spectacular, entirely fake
     results.
  2. COSTS. Taker fees and funding are subtracted from every trade. A strategy
     that trades often is comfortably profitable gross and reliably
     unprofitable net, and the difference is one subtraction.
  3. THE HOLDOUT. The window is split once, by time, and the later portion is
     never used for anything but final scoring. Optimising against it, even
     once, ends its usefulness permanently.
"""
import json, subprocess, sys, math, os

TAKER_FEE = 0.00045        # Hyperliquid taker, conservative
FUNDING_PER_BAR = 0.00001  # rough hourly carry
SPLIT = 0.7                # 70% train, 30% held out


def load_bars(coin, interval, count):
    out = subprocess.run(
        [sys.executable, "bin/hyperliquid.py", "candles", coin, interval, str(count)],
        capture_output=True, text=True, timeout=60,
    )
    if out.returncode != 0:
        raise SystemExit(f"could not load bars: {out.stderr[:200]}")
    return [
        {"t": b["t"], "o": float(b["o"]), "h": float(b["h"]),
         "l": float(b["l"]), "c": float(b["c"]), "v": float(b["v"])}
        for b in json.loads(out.stdout)
    ]


def sharpe(returns):
    """Annualised, on hourly bars. Zero when there is nothing to measure."""
    if len(returns) < 2:
        return 0.0
    mean = sum(returns) / len(returns)
    var = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
    if var <= 0:
        return 0.0
    return (mean / math.sqrt(var)) * math.sqrt(24 * 365)


def run(spec, bars):
    """Walk the bars, one decision per bar, acting on the NEXT open."""
    sys.path.insert(0, "bin")
    try:
        import strategy
    except ImportError:
        return {"sharpe": 0.0, "trades": 0, "note": "no bin/strategy.py yet"}

    position, entry, returns, trades = 0, 0.0, [], 0
    for i in range(len(bars) - 1):
        # Decide from bars up to and including i...
        want = strategy.signal(bars[: i + 1], spec)
        # ...and act at i+1's open. This is the lookahead guard.
        fill = bars[i + 1]["o"]
        if want != position:
            if position != 0:
                gross = (fill - entry) / entry * position
                returns.append(gross - TAKER_FEE * 2 - FUNDING_PER_BAR)
                trades += 1
            position, entry = want, fill
    return {"sharpe": sharpe(returns), "trades": trades,
            "bars": len(bars), "net_return": sum(returns)}


def main(argv):
    spec_path = argv[0] if argv else "state/candidate.json"
    window = "in-sample"
    if "--window" in argv:
        window = argv[argv.index("--window") + 1]
    try:
        with open(spec_path) as h:
            spec = json.load(h)
    except (OSError, ValueError):
        spec = {}

    bars = load_bars(spec.get("coin", "BTC"), spec.get("interval", "1h"), 1000)
    cut = int(len(bars) * SPLIT)
    # The split is by TIME and it is fixed. A random split would leak the
    # future into the past through overlapping windows.
    chosen = bars[:cut] if "in" in window else bars[cut:]
    result = run(spec, chosen)
    result["window"] = window
    print(json.dumps(result, indent=2))
    print(f"\nSHARPE {result['sharpe']:.4f}")


if __name__ == "__main__":
    main(sys.argv[1:])
