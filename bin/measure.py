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
from engine import backtest, cfg_with, simulate  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "state/candles"

NAUNET_HELDOUT = ["ADAUSDT", "LTCUSDT", "TRXUSDT", "DOTUSDT", "ATOMUSDT", "UNIUSDT",
                  "ETCUSDT", "XLMUSDT", "AAVEUSDT", "ALGOUSDT", "SANDUSDT", "XTZUSDT"]
NAUNET_FRESH = ["FILUSDT", "INJUSDT", "SUIUSDT", "APTUSDT", "OPUSDT", "NEARUSDT",
                "RUNEUSDT", "GMTUSDT", "FETUSDT", "SEIUSDT", "TIAUSDT", "WLDUSDT"]
UNSELECTED = ["AVAXUSDT", "LINKUSDT", "MATICUSDT", "ICPUSDT", "IMXUSDT", "STXUSDT",
              "ARBUSDT", "GRTUSDT", "LDOUSDT", "RENDERUSDT", "PYTHUSDT", "JUPUSDT",
              "ENAUSDT", "ONDOUSDT", "CRVUSDT", "AXSUSDT", "CHZUSDT", "GALAUSDT"]
GROUPS = {
    "heldout": NAUNET_HELDOUT,
    "fresh": NAUNET_FRESH,
    "naunet": NAUNET_HELDOUT + NAUNET_FRESH,
    "unselected": UNSELECTED,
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


def run_leg(leg, universe, window, missing):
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
        for f in backtest(candles, cfg):
            f.risk_mul = risk_mul
            fills.append(f)
    return fills, f"swing/{interval}"


def score(combo, universe, fold, folds):
    window = None
    if folds > 1:
        start, end = fold_calendar(combo["legs"], universe)
        width = (end - start) / folds
        window = (start + (fold - 1) * width, start + fold * width)
    missing = set()
    fills, labels = [], []
    for leg in combo["legs"]:
        got, label = run_leg(leg, universe, window, missing)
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
        "avg_hold_days": round(sum(f.exit_time - f.entry_time for f in fills) / n / 86400, 2) if n else 0,
        "win_rate": round(sum(1 for f in fills if f.r > 0) / n, 4) if n else 0,
        "years": round(years, 2),
        "symbols": len(universe),
        "fold": f"{fold}/{folds}" if folds > 1 else "all",
        "legs": labels,
        "engine": "bin/engine.py",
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


def main(argv):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--config")
    p.add_argument("--preset", default="fast-risky")
    p.add_argument("--group", default="unselected", choices=sorted(GROUPS))
    p.add_argument("--fold", type=int, default=1)
    p.add_argument("--folds", type=int, default=1)
    p.add_argument("--emit")
    p.add_argument("--fidelity", action="store_true")
    args = p.parse_args(argv)

    if args.fidelity:
        return fidelity()

    combo = json.loads(Path(args.config).read_text()) if args.config else PRESET[args.preset]
    result = score(combo, GROUPS[args.group], max(1, args.fold), max(1, args.folds))
    result["group"] = args.group
    out = json.dumps(result, indent=2)
    print(out)
    if args.emit:
        d = ROOT / args.emit
        d.mkdir(parents=True, exist_ok=True)
        (d / "result.json").write_text(out)
        (d / "annualized_return").write_text(str(result["annualized_return"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
