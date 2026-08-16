#!/usr/bin/env python3
"""Measure a combo with THIS repository's own engine.

The Python twin of `bin/naunet_combo.mjs`. Same universes, same fold calendar,
same portfolio walk — but the signal comes from `bin/engine.py`, which this
system owns and may rewrite, rather than from naunet.

    python3 bin/measure.py --config state/strategy.json --group unselected \
        --fold 2 --folds 5 --emit state/score/baseline
    python3 bin/measure.py --fidelity        # port vs the naunet reference

Candles are read from state/candles/, which `bin/naunet_combo.mjs` fills. This
script never reaches the network: a missing symbol is skipped and named, so a
measurement can never quietly become a measurement of fewer symbols.
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine as default_engine  # noqa: E402
import knowledge  # noqa: E402
from engine import cfg_with, simulate  # noqa: E402

# The candidate may replace the SIGNAL, not only its knobs.
#
# This is what makes the search "any rule computable from OHLCV bars" rather
# than "the swing rule with different numbers". money/ideas proposes strategies
# in free prose — a microstructure read, a flow read, a seasonality read — and
# before this, none of them could be tried: every candidate collapsed to a
# Donchian breakout with a different channel length, because that was the only
# thing the evaluator could run. The knobs are a dozen dimensions someone has
# already swept. The rule is open.
#
# A candidate engine is an ordinary Python module exposing `plan(candles, cfg)`
# and reusing everything else from bin/engine.py. It reads ONLY `candles` — the
# rule naunet states and the one that keeps a backtest honest: a clock, a file
# or the network makes the measurement something live trading will not
# reproduce, and the difference looks exactly like alpha.
def load_engine(path: str | None):
    if not path:
        return default_engine
    import importlib.util
    spec = importlib.util.spec_from_file_location("candidate_engine", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not hasattr(mod, "plan"):
        raise ValueError("candidate engine must expose plan(candles, cfg)")
    if not hasattr(mod, "backtest"):
        candidate_plan = mod.plan

        def candidate_backtest(candles, cfg):
            return default_engine.backtest(candles, cfg, planner=candidate_plan)

        mod.backtest = candidate_backtest
    if not hasattr(mod, "simulate"):
        mod.simulate = default_engine.simulate
    return mod

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "state/candles"

NAUNET_HELDOUT = ["ADAUSDT", "LTCUSDT", "TRXUSDT", "DOTUSDT", "ATOMUSDT", "UNIUSDT",
                  "ETCUSDT", "XLMUSDT", "AAVEUSDT", "ALGOUSDT", "SANDUSDT", "XTZUSDT"]
NAUNET_FRESH = ["FILUSDT", "INJUSDT", "SUIUSDT", "APTUSDT", "OPUSDT", "NEARUSDT",
                "RUNEUSDT", "GMTUSDT", "FETUSDT", "SEIUSDT", "TIAUSDT", "WLDUSDT"]
# Everything liquid that naunet never tuned on. Wide on purpose: a portfolio
# edge is a claim about MARKETS, not about eighteen of them, and a rule that
# only pays on a handful is a rule fitted to that handful. Symbols with no
# cached candles are named in `missing_data` rather than silently dropped.
UNSELECTED = [
    "AVAXUSDT", "LINKUSDT", "MATICUSDT", "ICPUSDT", "IMXUSDT", "STXUSDT",
    "ARBUSDT", "GRTUSDT", "LDOUSDT", "RENDERUSDT", "PYTHUSDT", "JUPUSDT",
    "ENAUSDT", "ONDOUSDT", "CRVUSDT", "AXSUSDT", "CHZUSDT", "GALAUSDT",
    "DOGEUSDT", "SHIBUSDT", "PEPEUSDT", "WIFUSDT", "BONKUSDT", "FLOKIUSDT",
    "APEUSDT", "MANAUSDT", "ENJUSDT", "FLOWUSDT", "EGLDUSDT", "THETAUSDT",
    "KAVAUSDT", "ZILUSDT", "IOTAUSDT", "NEOUSDT", "QNTUSDT", "MKRUSDT",
    "SNXUSDT", "COMPUSDT", "YFIUSDT", "SUSHIUSDT", "1INCHUSDT", "BALUSDT",
    "ZRXUSDT", "BATUSDT", "ANKRUSDT", "CELOUSDT", "SKLUSDT", "OCEANUSDT",
    "ROSEUSDT", "ONEUSDT", "HBARUSDT", "VETUSDT", "VETUSDT", "VETUSDT",
]
UNSELECTED = sorted(set(UNSELECTED))
GROUPS = {
    "heldout": NAUNET_HELDOUT,
    "fresh": NAUNET_FRESH,
    "naunet": NAUNET_HELDOUT + NAUNET_FRESH,
    "unselected": UNSELECTED,
    # Temporal separation is performed by --fold/--folds. These aliases are
    # the Rebis cycle's names for the two measurements, and a candidate's own
    # `symbols` overrides both with its Hyperliquid research ticket.
    "train": UNSELECTED,
    "test": UNSELECTED,
}

LEGS_FAST = [
    {"engine": "swing", "interval": "4h", "riskMul": 1},
    {"engine": "swing", "interval": "1h", "swingDonchian": 30, "swingMaxHold": 120, "riskMul": 0.4},
]
PRESET = {
    "fast": {"name": "fast ★", "riskPct": 1.5, "maxConcurrent": 10, "legs": LEGS_FAST},
    "fast-risky": {"name": "fast risky ★★", "riskPct": 2, "maxConcurrent": 14, "legs": LEGS_FAST},
    "swing": {"name": "swing only", "riskPct": 2, "maxConcurrent": 7,
              "legs": [{"engine": "swing", "interval": "4h", "riskMul": 1}]},
}

CFG_KEYS = {"swingMode", "swingLongOnly", "swingDonchian", "swingEmaFast", "swingStopAtr",
            "swingTargetAtr", "swingMaxHold", "withTrendOnly", "cooldownBars", "minRR", "lookback"}


def leg_spec(leg):
    engine = leg.get("engine", "swing")
    interval = leg.get("interval", "1h" if engine == "fast" else "4h")
    return interval, leg.get("bars", 20000 if interval == "1h" else 8000)


def load(symbol, interval, bars):
    path = CACHE / f"{symbol}-{interval}-{bars}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text())


def fold_calendar(legs, universe):
    """The union span, split into folds. See naunet_combo.mjs for why union."""
    start, end = math.inf, -math.inf
    for leg in legs:
        interval, bars = leg_spec(leg)
        for s in universe:
            candles = load(s, interval, bars)
            if not candles or len(candles) < 400:
                continue
            start = min(start, candles[0]["time"])
            end = max(end, candles[-1]["time"])
    return start, end


def run_leg(leg, universe, window, missing, eng):
    interval, bars = leg_spec(leg)
    risk_mul = leg.get("riskMul", 1)
    cfg = cfg_with({k: v for k, v in leg.items() if k in CFG_KEYS})
    fills = []
    for s in universe:
        candles = load(s, interval, bars)
        if candles is None:
            missing.add(f"{s}-{interval}")
            continue
        if window:
            candles = [c for c in candles if window[0] <= c["time"] < window[1]]
        if len(candles) < 400:
            continue
        for f in eng.backtest(candles, cfg):
            f.risk_mul = risk_mul
            fills.append(f)
    return fills, f"swing/{interval}"


def score(combo, universe, fold, folds, eng=None, window_mode="test"):
    eng = eng or default_engine
    window = None
    if folds > 1:
        start, end = fold_calendar(combo["legs"], universe)
        if not math.isfinite(start) or not math.isfinite(end) or end <= start:
            raise ValueError("no common candle span for requested universe")
        # folds+1 blocks: fold k trains on everything before its unseen test
        # block. This gives fold 1 a real training block instead of an empty
        # prefix and never scores train and test on the same timestamps.
        width = (end - start) / (folds + 1)
        boundary = start + fold * width
        window = ((start, boundary) if window_mode == "train"
                  else (boundary, boundary + width))
    missing = set()
    fills, labels = [], []
    for leg in combo["legs"]:
        got, label = run_leg(leg, universe, window, missing, eng)
        fills += got
        labels.append(label + (f"×{leg['riskMul']}" if leg.get("riskMul", 1) != 1 else ""))
    if window:
        years = (window[1] - window[0]) / 31_557_600
    else:
        times = [f.entry_time for f in fills] + [f.exit_time for f in fills]
        years = (max(times) - min(times)) / 31_557_600 if times else 0
    r = simulate(fills, years, combo.get("riskPct", 1), combo.get("maxConcurrent", 10),
                 combo.get("marginCap", True), combo.get("maxLeverage", 3))
    n = len(fills)
    return {
        "name": combo.get("name", "candidate"),
        "annualized_return": r["cagr"] / 100,
        "cagr_pct": round(r["cagr"], 2),
        "max_drawdown_pct": round(r["maxDD"], 2),
        "calmar": round(r["cagr"] / r["maxDD"], 3) if r["maxDD"] > 0 else None,
        "trades": n,
        "taken": r["taken"],
        "skipped": r["skipped"],
        "fees_paid": round(r["feesPaid"], 2),
        "slippage_cost": round(r["slippageCost"], 2),
        "funding_paid": round(r["fundingPaid"], 2),
        "cost_model": r["costModel"],
        "avg_hold_days": round(sum(f.exit_time - f.entry_time for f in fills) / n / 86400, 2) if n else 0,
        "win_rate": round(sum(1 for f in fills if f.r > 0) / n, 4) if n else 0,
        "years": round(years, 2),
        "symbols": len(universe),
        "fold": f"{fold}/{folds}" if folds > 1 else "all",
        "legs": labels,
        "engine": getattr(eng, "__file__", "bin/engine.py"),
        # Never let a thinner measurement pass as the same measurement.
        "missing_data": sorted(missing),
    }


def fidelity():
    """The port against the reference it was ported from.

    `bin/naunet_combo.mjs` imports naunet's real signal; this imports our copy.
    Given the same symbols and the same fold they must agree, and a rewrite of
    bin/engine.py that breaks the engine shows up here as drift rather than as
    a run that quietly measures something else.
    """
    worst = 0.0
    for key in ("swing", "fast", "fast-risky"):
        ours = score(PRESET[key], GROUPS["unselected"], 1, 1)
        ref = subprocess.run(
            ["node", "--experimental-strip-types", "bin/naunet_combo.mjs",
             "--preset", key, "--group", "unselected"],
            cwd=ROOT, capture_output=True, text=True)
        if ref.returncode != 0:
            print(f"{key}: reference failed — {ref.stderr.strip()[:200]}")
            return 1
        theirs = json.loads(ref.stdout)
        a, b = ours["cagr_pct"], theirs["cagr_pct"]
        drift = abs(a - b) / abs(b) if b else (0 if a == b else 1)
        worst = max(worst, drift)
        print(f"{key:11} ours {a:>8.2f}%/yr ({ours['trades']:>4} trades)  ·  "
              f"naunet {b:>8.2f}%/yr ({theirs['trades']:>4} trades)  ·  drift {drift * 100:.1f}%")
    ok = worst < 0.05
    print("\nFIDELITY OK" if ok else f"\nFIDELITY FAILED · worst drift {worst * 100:.1f}%")
    return 0 if ok else 1


# The grid every emitted ratio sits on, and the same one bin/backtest.py uses.
# Named rather than silent: the Rebis numeric plane is exact and refuses a
# decimal, so a number crossing over is rounded here rather than at a precision
# nobody chose.
GRID = 10_000

# Every port `modules/money/cycle.rebis` reads, and what it should say when the
# measurement did not happen. This list is a CONTRACT with c-verdict: a port it
# reads and this does not write is a decline, and a decline ends the run.
#
# It is written twice — once as this placeholder set before any work begins,
# and again with the real values if the work finishes. Not belt-and-braces:
# scoring reads candles, imports a candidate engine the system wrote minutes
# ago, and walks a portfolio, so it can raise, hang until the host kills it, or
# take a SIGKILL from the supervisor. Every one of those used to leave the
# directory empty. Writing the degenerate set FIRST means the ports exist from
# the moment the process does, so the worst case is a measurement that reads as
# meaningless — which is a thing the cycle already knows how to reject — rather
# than a missing file, which is a thing it cannot survive.
ABSENT = {"annualized_return": f"0/{GRID}", "net_return": f"0/{GRID}",
          "sharpe": f"0/{GRID}", "max_drawdown": f"0/{GRID}",
          "bars": "0", "trades": "0", "degenerate": "1"}


def as_ratio(value, grid=GRID):
    """A decimal as an exact ratio the Rebis numeric plane can read."""
    if value != value or value in (float("inf"), float("-inf")):
        return f"0/{grid}"
    return f"{round(value * grid)}/{grid}"


def emit_placeholders(directory):
    """Claim every port with a degenerate value, before any work is attempted."""
    directory.mkdir(parents=True, exist_ok=True)
    for port, value in ABSENT.items():
        (directory / port).write_text(value)


def emit_scalars(directory, result, out):
    """One metric per file, as an exact ratio, for `(&: path)` to obtain.

    A directory of scalars rather than the JSON, because an obtain hands a
    program the whole file as one value and a JSON object does not read as a
    quantity. This is the seam that lets every comparison downstream happen in
    the numeric plane at zero model calls.
    """
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "result.json").write_text(out)
    (directory / "annualized_return").write_text(as_ratio(result["annualized_return"]))
    (directory / "net_return").write_text(as_ratio(result.get("net_return", 0.0)))
    (directory / "sharpe").write_text(as_ratio(result.get("sharpe", 0.0)))
    (directory / "max_drawdown").write_text(
        as_ratio(result.get("max_drawdown_pct", 0.0) / 100))
    (directory / "bars").write_text(str(result.get("bars", 0)))
    (directory / "trades").write_text(str(result["trades"]))
    # Already 0 or 1, which is exactly what `%` reads — so the cycle can gate on
    # "was this measurement even meaningful" without spending a model call.
    (directory / "degenerate").write_text(str(degenerate(result)))


def degenerate(result):
    """Is this measurement unusable as evidence? 1 if so.

    Not a quality judgement — a terrible strategy measured correctly is a fine
    measurement and scores 0 here. This asks whether there is anything to
    compare at all, and the cycle's `c-meaningful` gate turns a 1 into a
    rejected round rather than a stopped one.
    """
    r = result.get("annualized_return", 0.0)
    return int(
        result.get("trades", 0) == 0          # nothing was traded
        or result.get("years", 0) <= 0        # no time elapsed to annualise over
        or r != r                             # NaN
        or r in (float("inf"), float("-inf"))
    )


def main(argv):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--config")
    p.add_argument("--preset", default="fast-risky")
    p.add_argument("--group", default="unselected", choices=sorted(GROUPS))
    p.add_argument("--fold", type=int, default=1)
    p.add_argument("--folds", type=int, default=1)
    p.add_argument("--emit")
    p.add_argument("--fidelity", action="store_true")
    p.add_argument("--engine", help="a candidate module exposing plan(candles, cfg)")
    args = p.parse_args(argv)

    if args.fidelity:
        return fidelity()

    # Claim the ports before doing anything that can fail. From here on the
    # directory always reads as a complete, meaningless measurement; success
    # overwrites it with a meaningful one. Nothing between these two points can
    # leave the cycle with a port that is not there.
    emitting = (ROOT / args.emit) if args.emit else None
    if emitting:
        emit_placeholders(emitting)

    try:
        combo = json.loads(Path(args.config).read_text()) if args.config else PRESET[args.preset]
        universe = combo.get("symbols") or GROUPS[args.group]
        if not isinstance(universe, list) or not universe or not all(
                isinstance(symbol, str) and symbol for symbol in universe):
            raise ValueError("config symbols must be a non-empty string list")
        result = score(combo, universe, max(1, args.fold), max(1, args.folds),
                       load_engine(args.engine),
                       args.group if args.group in ("train", "test") else "test")
    except Exception as exc:
        # The placeholders stand. Say why on stderr for the agent to report, and
        # exit non-zero — but the run downstream survives either way, which is
        # the difference between a failed round and a failed system.
        print(f"measurement failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        if emitting:
            (emitting / "error").write_text(f"{type(exc).__name__}: {exc}")
        return 1

    result["group"] = args.group
    out = json.dumps(result, indent=2)
    print(out)
    if emitting:
        emit_scalars(emitting, result, out)
    # Scheduling memory is written only after a complete measurement. Failed
    # attempts retain their placeholder files but do not make a ticket look
    # explored. The score remains computed above by the fixed instrument.
    if combo.get("symbols"):
        for symbol in combo["symbols"]:
            knowledge.record_experiment_data({
                "symbol": symbol,
                "strategy": combo.get("name", "candidate"),
                "fold": max(1, args.fold),
                "annualized_return": result.get("annualized_return"),
                "sharpe": result.get("sharpe"),
                "max_drawdown": result.get("max_drawdown_pct", 0) / 100,
                "accepted": False,
                "group": args.group,
            })
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
