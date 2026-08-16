#!/usr/bin/env python3
"""Measure one specification over one window of one frozen dataset. Nothing else.

This is a measuring instrument, not a decision. It does not choose a champion,
does not know what a holdout is for, and has no opinion about whether a number
is good — those are the system's judgements and they live in Rebis, in
`modules/money/cycle.rebis`. What lives here is the part a language cannot do
for itself: iterate ten thousand bars, apply costs, and reduce them to numbers.

## Why the window is a parameter and not a constant

There used to be a `SPLIT = 0.70` here, which meant this file decided the
measurement protocol. It cannot: whether the discipline is a single split or
walk-forward folds is exactly the kind of judgement that has to be reviewable in
one place, and that place is the Rebis cycle. So the caller names the window:

    --window train --split 70          bars[:70%]        single split
    --window test  --split 70          bars[70%:]
    --window train --fold 2 --folds 5  everything before block 2   walk-forward
    --window test  --fold 2 --folds 5  block 2 alone

Walk-forward is anchored: fold k trains on every bar before block k and tests on
block k, so each block is used as a holdout exactly once. That is the property a
loop which accumulates candidates forever needs, and the property a fixed 70/30
split loses the moment the second candidate is scored against it.

## Why every number is also written as a ratio

The Rebis numeric plane reads integers and ratios and refuses decimals —
`1.78` is diagnosed as "neither a quantity nor a name bound to one". So a metric
that has to reach a free comparison arrives as `17823/10000`. `--emit` writes one
scalar per file, which a program obtains with `(&: path)`: no model is asked to
read a number back, which is the only way a measurement that decides something
stays exact.

## The returns are per bar, which is what makes Sharpe mean anything

The previous version accumulated one return per TRADE and then annualised with a
hardcoded `sqrt(24 * 365)`, so a strategy trading ten times over seven hundred
hours had its Sharpe scaled as though each trade were an hour — inflating it by
a factor that grew the less it traded, and rewarding trading less rather than
trading better. Measured inflation was 4.6x to 6.2x, and one real run reported
-53.99, a value with no financial meaning.

Here the position is marked to market every bar, so the return series is per
bar, the annualisation factor is the dataset's own bar frequency, and turnover
and funding are charged where they are actually incurred.
"""
import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

# Hyperliquid taker fee, charged on notional turnover.
TAKER_FEE = 0.00045
# Funding, per bar, on held notional. Charged EVERY bar a position is open —
# the previous version charged it once per closed trade, which understated the
# cost of a long hold by the length of the hold. One of the strategy lenses is
# explicitly about carry, so a backtest that cannot price it will always find
# carry profitable.
FUNDING_PER_BAR = 0.00001
# One slippage tick beyond the fee, on turnover. A fill exactly at the next
# bar's open is a fiction that flatters every strategy that trades often.
SLIPPAGE = 0.00005
# The grid every emitted ratio sits on. Named, not silent: the numeric plane is
# exact and a decimal cannot enter it, so a number crossing over is rounded here
# rather than at a precision nobody chose.
GRID = 10_000
PERIODS_PER_YEAR = {"1m": 525_600, "3m": 175_200, "5m": 105_120, "15m": 35_040,
                    "30m": 17_520, "1h": 8_760, "2h": 4_380, "4h": 2_190,
                    "8h": 1_095, "12h": 730, "1d": 365, "3d": 122, "1w": 52}


def as_ratio(value, grid=GRID):
    """A decimal as an exact ratio the Rebis numeric plane can read."""
    if value != value or value in (float("inf"), float("-inf")):
        return f"0/{grid}"
    return f"{round(value * grid)}/{grid}"


def load_dataset(path):
    """A frozen snapshot, or a refusal.

    The hash is REQUIRED. It used to be checked only `if expected`, so a payload
    with no `sha256` skipped verification entirely — and the result was then
    stamped with a recomputed digest, so the output carried a hash that
    authenticated whatever had been done to the data.
    """
    payload = json.loads(Path(path).read_text())
    if not isinstance(payload, dict):
        raise ValueError("dataset must be an object with bars and a sha256")
    bars = payload.get("bars")
    if not isinstance(bars, list) or len(bars) < 10:
        raise ValueError("dataset must contain at least ten OHLCV bars")
    canonical = json.dumps(bars, sort_keys=True, separators=(",", ":")).encode()
    actual = hashlib.sha256(canonical).hexdigest()
    expected = payload.get("sha256")
    if not expected:
        raise ValueError("dataset has no sha256; refuse unfrozen data")
    if expected != actual:
        raise ValueError("dataset hash mismatch; refuse mutable or corrupted data")
    interval = payload.get("interval", "1h")
    if interval not in PERIODS_PER_YEAR:
        raise ValueError(f"unsupported dataset interval {interval!r}")
    ordered = [{"t": int(b["t"]), "o": float(b["o"]), "h": float(b["h"]),
                "l": float(b["l"]), "c": float(b["c"]), "v": float(b["v"])} for b in bars]
    # Monotonic timestamps are a hard requirement: a duplicated or reordered bar
    # is a strategy reading the future. Irregular SPACING is only reported —
    # a synthetic fixture numbers its bars 0,1,2 and is perfectly valid.
    stamps = [b["t"] for b in ordered]
    if any(later <= earlier for earlier, later in zip(stamps, stamps[1:])):
        raise ValueError("dataset timestamps are not strictly increasing")
    steps = [later - earlier for earlier, later in zip(stamps, stamps[1:])]
    common = max(set(steps), key=steps.count) if steps else 0
    gaps = sum(1 for step in steps if step != common)
    return ordered, actual, interval, gaps


def window(bars, name, split, fold, folds):
    """The bars this measurement may see.

    Anchored walk-forward when `folds` is given, otherwise one split. Either
    way the caller decides, and this only slices.
    """
    if folds:
        if not 0 <= fold < folds:
            raise ValueError(f"fold must be in 0..{folds - 1}")
        size = len(bars) // folds
        if size < 2:
            raise ValueError(f"{len(bars)} bars will not divide into {folds} folds")
        start = fold * size
        # Fold 0 has nothing before it, so it has no training window at all.
        # Saying so beats silently measuring an empty series.
        if name == "train" and fold == 0:
            raise ValueError("fold 0 has no preceding bars to train on")
        return bars[:start] if name == "train" else bars[start:start + size]
    if not 1 <= split <= 99:
        raise ValueError("split must be a whole percent between 1 and 99")
    cut = len(bars) * split // 100
    return bars[:cut] if name == "train" else bars[cut:]


def simulate(spec, bars):
    """Mark to market every bar. Returns one return per bar held.

    The decision at bar `index` is filled at `index + 1`'s open, so nothing
    reads a price it could not have traded on. Turnover is charged when the
    position changes and funding on every bar it is held.
    """
    sys.path.insert(0, str(Path(__file__).parent))
    import strategy
    returns, position, trades = [], 0, 0
    costs = {"fees": 0.0, "slippage": 0.0, "funding": 0.0}
    prices = [bar["o"] for bar in bars]
    for index in range(len(bars) - 2):
        desired = strategy.signal(bars[: index + 1], spec)
        if desired not in (-1, 0, 1):
            raise ValueError("strategy.signal must return -1, 0, or 1")
        turnover = abs(desired - position)
        if turnover:
            trades += 1
        costs["fees"] += turnover * TAKER_FEE
        costs["slippage"] += turnover * SLIPPAGE
        costs["funding"] += abs(desired) * FUNDING_PER_BAR
        entry, exit_price = prices[index + 1], prices[index + 2]
        move = (exit_price - entry) / entry if entry else 0.0
        returns.append(desired * move
                       - turnover * (TAKER_FEE + SLIPPAGE)
                       - abs(desired) * FUNDING_PER_BAR)
        position = desired
    if position:  # closing cost of whatever is still open at the end
        returns.append(-abs(position) * (TAKER_FEE + SLIPPAGE))
        costs["fees"] += abs(position) * TAKER_FEE
        costs["slippage"] += abs(position) * SLIPPAGE
        trades += 1
    return returns, trades, costs


def measure(returns, interval):
    """Reduce a per-bar return series to the numbers a decision needs."""
    periods = PERIODS_PER_YEAR[interval]
    count = len(returns)
    equity = 1.0
    peak, drawdown = 1.0, 0.0
    for item in returns:
        equity *= 1 + item
        peak = max(peak, equity)
        drawdown = max(drawdown, (peak - equity) / peak if peak else 0.0)
    total = equity - 1
    if count >= 2:
        mean = sum(returns) / count
        variance = sum((item - mean) ** 2 for item in returns) / (count - 1)
        # Per-bar returns annualised by the dataset's own bar frequency. Both
        # halves of that sentence were wrong before.
        sharpe = 0.0 if variance <= 0 else mean / math.sqrt(variance) * math.sqrt(periods)
    else:
        sharpe = 0.0
    # Compound the measured equity, never a sum of per-trade returns raised to
    # a power — that mixed an additive series with a geometric extrapolation.
    annual = -1.0 if equity <= 0 else equity ** (periods / max(count, 1)) - 1
    # A Sharpe past this is not a discovery, but it is not necessarily an error
    # either: a near-noiseless series legitimately produces one, which is what a
    # synthetic ramp is. So it is FLAGGED and still reported, never refused —
    # refusing would make an extreme measurement indistinguishable from a
    # backtest that could not run, and deciding what to do about it is the
    # cycle's judgement rather than this instrument's.
    return {"sharpe": round(sharpe, 8), "net_return": round(total, 8),
            "annualized_return": round(annual, 8),
            "max_drawdown": round(drawdown, 8), "bars": count,
            "degenerate": 0 if -20 <= sharpe <= 20 else 1}


def emit_scalars(directory, result):
    """One metric per file, as an exact ratio, for `(&: path)` to obtain.

    A directory of scalars rather than the JSON below, because an obtain hands a
    program the whole file as one value and a JSON object does not read as a
    quantity. This is the seam that lets every comparison downstream happen in
    the numeric plane at zero model calls.
    """
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    for key in ("sharpe", "net_return", "annualized_return", "max_drawdown"):
        (target / key).write_text(as_ratio(result[key]))
    (target / "bars").write_text(str(result["bars"]))
    (target / "trades").write_text(str(result["trades"]))
    # Already 0 or 1, which is exactly what `%` reads — so a cycle can gate on
    # "was this measurement even meaningful" without spending a model call.
    (target / "degenerate").write_text(str(result["degenerate"]))


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("spec")
    parser.add_argument("--data", required=True)
    parser.add_argument("--window", choices=("train", "test"), default="train")
    parser.add_argument("--split", type=int, default=70,
                        help="whole percent of bars used for training (single split)")
    parser.add_argument("--fold", type=int, default=0)
    parser.add_argument("--folds", type=int, default=0,
                        help="number of walk-forward folds; 0 selects the single split")
    parser.add_argument("--emit", help="directory to write one exact ratio per metric")
    args = parser.parse_args(argv)
    spec = json.loads(Path(args.spec).read_text())
    bars, digest, interval, gaps = load_dataset(args.data)
    selected = window(bars, args.window, args.split, args.fold, args.folds)
    if len(selected) < 4:
        raise ValueError(f"{args.window} window has only {len(selected)} bars")
    returns, trades, costs = simulate(spec, selected)
    result = measure(returns, interval)
    result.update(trades=trades, window=args.window, interval=interval,
                  dataset_sha256=digest, dataset_bars=len(bars), gap_bars=gaps,
                  fees_paid=round(costs["fees"], 8),
                  slippage_cost=round(costs["slippage"], 8),
                  funding_paid=round(costs["funding"], 8),
                  cost_model={"taker_fee_per_side": TAKER_FEE,
                              "slippage_per_fill": SLIPPAGE,
                              "funding_per_bar": FUNDING_PER_BAR},
                  protocol=(f"walk-forward fold {args.fold}/{args.folds}"
                            if args.folds else f"split {args.split}%"))
    result["ratios"] = {key: as_ratio(result[key]) for key in
                        ("sharpe", "net_return", "annualized_return", "max_drawdown")}
    if args.emit:
        emit_scalars(args.emit, result)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (ValueError, KeyError, OSError, json.JSONDecodeError) as error:
        # A named failure on stderr and a non-zero status: the caller has to be
        # able to tell "this did not measure" from "this measured badly".
        print(f"backtest: {error}", file=sys.stderr)
        raise SystemExit(1)
