#!/usr/bin/env python3
"""The trading engine — this system's own copy, and the thing it grows.

Ported from naunet (`src/trade/bot/swing-plan.ts`, the swing/ATR parts of
`plan.ts`, and the execution loop of `backtest.ts`) so that the SIGNAL is
material this repository can rewrite. That is the whole reason the port exists.

    An imported engine can only have its knobs turned. `riskPct`,
    `maxConcurrent`, `swingDonchian` and the rest are a search space of maybe a
    dozen dimensions, already swept by the people who wrote it — which is why
    the presets are where they are. A system asked to "improve the bot" against
    an imported signal will spend every round rediscovering that the defaults
    were well chosen. Owning the code turns the entry rule, the exit rule and
    the sizing into things a round can change.

`money/rewrite` may rewrite this file. `bin/naunet_combo.mjs` remains beside it,
unchanged and importing naunet read-only: it is the REFERENCE. `--fidelity`
compares this port against it, so a rewrite that breaks the engine is caught by
a number rather than by a later run behaving strangely.

── the contract a rewrite must keep ──────────────────────────────────────────

`plan(candles, cfg)` reads ONLY `candles` — no clock, no file, no network.
naunet states the reason and it is the load-bearing rule here too: anything else
makes the backtest measure something the live system will not reproduce, and the
difference will look like alpha.

── what is deliberately NOT ported ───────────────────────────────────────────

The limit/passive entry path, the Fibonacci embargo/expiry, the chain queue, and
the break-even stop. The swing engine sets `passiveEntries: false`,
`breakEvenAtR: 0`, and returns `chain: []`, so none of them can fire for the
configuration this system runs. Porting dead branches would mean carrying code
no test exercises. If a rewrite wants passive entries it must port that path
too, and say so.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, replace

# naunet's DEFAULT_BOT_CONFIG, for the keys the swing engine reads.
DEFAULTS = {
    "engine": "swing",
    "swingMode": "breakout",      # breakout | pullback | both
    "swingLongOnly": False,
    "swingDonchian": 55,
    "swingEmaFast": 20,
    "swingStopAtr": 4,
    "swingTargetAtr": 0,          # 0 = uncapped; the tail is the edge
    "swingMaxHold": 240,
    "withTrendOnly": True,
    "cooldownBars": 20,
    "minRR": 1,
    "lookback": 120,
    "riskPct": 2,
    "sizePct": 0,
    "maxLeverage": 3,
}

SWING_MIN_BARS = 60
FEE_PCT = 0.045       # per fill side, % of notional
SLIPPAGE_PCT = 0.02   # per fill, % adverse
# Conservative funding reserve per hour of held notional. Historical funding
# snapshots can replace this estimate when present; omitting carry altogether
# makes long-duration perpetual strategies look artificially attractive.
FUNDING_PCT_PER_HOUR = 0.00125
START_BALANCE = 10000


def cfg_with(overrides: dict | None = None) -> dict:
    out = dict(DEFAULTS)
    for key, value in (overrides or {}).items():
        if key in out:
            out[key] = value
    return out


# ── indicators ───────────────────────────────────────────────────────────────

def atr_abs(candles, n: int = 14):
    """ATR(n) in PRICE units — Wilder's true range, simple mean (naunet's atrAbs)."""
    if len(candles) < n + 1:
        return None
    total = 0.0
    for i in range(len(candles) - n, len(candles)):
        c, prev = candles[i], candles[i - 1]
        total += max(c["high"] - c["low"],
                     abs(c["high"] - prev["close"]),
                     abs(c["low"] - prev["close"]))
    return total / n


def ema_series(xs, n: int):
    """Standard 2/(n+1) smoothing, SMA-seeded. NaN before the seed is complete."""
    out = [float("nan")] * len(xs)
    if len(xs) < n:
        return out
    out[n - 1] = sum(xs[:n]) / n
    k = 2 / (n + 1)
    for i in range(n, len(xs)):
        out[i] = xs[i] * k + out[i - 1] * (1 - k)
    return out


def larger_trend_lean(closes):
    """The shared 50/200 trend definition. None when there is not enough history."""
    def sma(n):
        return sum(closes[-n:]) / n
    if len(closes) >= 200:
        return sma(50) >= sma(200)
    if len(closes) >= 50:
        return sma(20) >= sma(50)
    return None


# ── the signal ───────────────────────────────────────────────────────────────

@dataclass
class Trade:
    side: str          # "long" | "short"
    entry: float
    stop: float
    target: float
    rr: float
    label: str         # "breakout" | "pullback"


def plan(candles, cfg) -> Trade | None:
    """The gated swing plan off the window's last closed bar.

    Returns the trade to place, or None. Deterministic on any input.
    """
    if len(candles) < SWING_MIN_BARS:
        return None
    last = len(candles) - 1
    closes = [c["close"] for c in candles]
    price = closes[last]
    atr = atr_abs(candles)
    if not (price > 0) or atr is None or not (atr > 0):
        return None

    trend_up = larger_trend_lean(closes)

    # Donchian channel of the PRIOR n bars — the current bar must close beyond it.
    n = max(5, round(cfg["swingDonchian"]))
    hi, lo = -math.inf, math.inf
    for i in range(max(0, last - n), last):
        hi = max(hi, candles[i]["high"])
        lo = min(lo, candles[i]["low"])

    ema = ema_series(closes, max(2, round(cfg["swingEmaFast"])))
    ema_now, ema_prev = ema[last], ema[last - 1]
    prev_close = closes[last - 1]

    want_breakout = cfg["swingMode"] != "pullback"
    want_pullback = cfg["swingMode"] != "breakout"
    finite = math.isfinite(ema_now) and math.isfinite(ema_prev)

    breakout_up = want_breakout and price > hi and prev_close <= hi
    breakout_down = want_breakout and price < lo and prev_close >= lo
    pullback_up = want_pullback and trend_up is True and finite and prev_close < ema_prev and price > ema_now
    pullback_down = want_pullback and trend_up is False and finite and prev_close > ema_prev and price < ema_now

    # Breakout outranks pullback when both fire — the stronger statement.
    if breakout_up or breakout_down:
        signal, dir_up = "breakout", breakout_up
    elif pullback_up or pullback_down:
        signal, dir_up = "pullback", pullback_up
    else:
        return None

    if cfg["swingLongOnly"] and dir_up is False:
        return None

    # The with-trend gate. Pullbacks are trend-side by construction, so this
    # really filters counter-trend breakouts.
    if cfg["withTrendOnly"] and trend_up is not None and dir_up != trend_up:
        return None

    d = 1 if dir_up else -1
    stop = price - d * cfg["swingStopAtr"] * atr
    capped = cfg["swingTargetAtr"] > 0
    # Uncapped parks the level 1000×ATR away so the take-profit never fires: the
    # structural stop and the time-stop govern the exit and the trend runs.
    target = price + d * (cfg["swingTargetAtr"] if capped else 1000) * atr
    risk = abs(price - stop)
    if risk / price < 0.001:      # degenerate stop — ATR under the noise floor
        return None
    rr = round(cfg["swingTargetAtr"] / cfg["swingStopAtr"], 2) if capped else max(cfg["minRR"], 2)
    if rr < cfg["minRR"]:
        return None
    return Trade("long" if dir_up else "short", price, stop, target, rr, signal)


def size_for_risk(equity: float, entry: float, stop: float, cfg) -> int:
    if cfg["sizePct"] > 0 and equity > 0:
        return math.floor(equity * min(100, cfg["sizePct"]) / 100)
    stop_frac = abs(entry - stop) / entry if entry > 0 else 0
    if stop_frac <= 0 or equity <= 0:
        return 0
    by_risk = (equity * cfg["riskPct"]) / 100 / stop_frac
    return math.floor(min(by_risk, equity * cfg["maxLeverage"]))


# ── the execution walk ───────────────────────────────────────────────────────

@dataclass
class Fill:
    side: str
    entry_time: int
    exit_time: int
    r: float
    stop_frac: float
    reason: str
    fee_r: float = 0.0
    slippage_r: float = 0.0
    funding_r: float = 0.0


def backtest(candles, cfg, planner=None) -> list[Fill]:
    """One symbol, one leg. Market entries at the NEXT bar's open.

    The signal is always a previous close — never the bar that produced it —
    which is what keeps the measurement free of lookahead.
    """
    planner = planner or plan
    warmup = max(cfg["lookback"], 30)
    slip = SLIPPAGE_PCT / 100
    fee = FEE_PCT / 100
    funding_per_hour = FUNDING_PCT_PER_HOUR / 100
    equity = float(START_BALANCE)
    out: list[Fill] = []

    pending: Trade | None = None
    open_t = None
    cooldown_until = -1
    hold = cfg["swingMaxHold"]

    def slipped(px, side, entering):
        against = 1 if ((side == "long") == entering) else -1
        return px * (1 + against * slip)

    def close_trade(t, raw_exit, time, index, reason):
        nonlocal equity, open_t, cooldown_until
        exit_px = slipped(raw_exit, t["side"], False)
        units = t["notional"] / t["fill"]
        gross = (exit_px - t["fill"] if t["side"] == "long" else t["fill"] - exit_px) * units
        fees = fee * (t["notional"] + units * exit_px)
        held_hours = max(0.0, (time - t["entry_time"]) / 3600)
        funding = t["notional"] * funding_per_hour * held_hours
        entry_slippage = abs(t["fill"] - t["raw_entry"]) * units
        exit_slippage = abs(exit_px - raw_exit) * units
        slippage_cost = entry_slippage + exit_slippage
        pnl = gross - fees - funding
        equity += pnl
        # naunet stores the trade record through `r2` — two decimals — and the
        # portfolio walk then compounds THOSE numbers. Keeping full precision
        # here looks more accurate and is simply a different simulation: over
        # ~3400 trades the unrounded `r` drifted the combo CAGR by up to 11%
        # against the reference. Round where naunet rounds.
        r2 = lambda x: round(x * 100) / 100
        entry_r, stop_r = r2(t["fill"]), r2(t["stop"])
        out.append(Fill(
            side=t["side"], entry_time=t["entry_time"], exit_time=time,
            r=r2(pnl / t["risk_usd"]) if t["risk_usd"] > 0 else 0.0,
            stop_frac=abs(entry_r - stop_r) / entry_r if entry_r > 0 else 0.0,
            reason=reason,
            fee_r=fees / t["risk_usd"] if t["risk_usd"] > 0 else 0.0,
            slippage_r=slippage_cost / t["risk_usd"] if t["risk_usd"] > 0 else 0.0,
            funding_r=funding / t["risk_usd"] if t["risk_usd"] > 0 else 0.0,
        ))
        open_t = None
        if reason == "sl":
            cooldown_until = index + cfg["cooldownBars"]

    for i in range(warmup, len(candles)):
        bar = candles[i]

        # 1) A queued market leg fills at this bar's open. A bar that gapped
        #    through the stop or the target has already resolved the setup —
        #    stand aside rather than chase it.
        if open_t is None and pending is not None:
            leg = pending
            gap_stopped = bar["open"] <= leg.stop if leg.side == "long" else bar["open"] >= leg.stop
            gap_done = bar["open"] >= leg.target if leg.side == "long" else bar["open"] <= leg.target
            pending = None
            if not (gap_stopped or gap_done):
                fill = slipped(bar["open"], leg.side, True)
                notional = size_for_risk(equity, fill, leg.stop, cfg)
                if notional >= 10:
                    open_t = {
                        "side": leg.side, "fill": fill, "notional": notional,
                        "raw_entry": bar["open"],
                        "risk_usd": notional * (abs(fill - leg.stop) / fill),
                        "stop": leg.stop, "target": leg.target,
                        "entry_index": i, "entry_time": bar["time"],
                    }

        # 2) Manage the open trade. Stop before target — the conservative order,
        #    because intrabar sequence is unknowable.
        if open_t is not None and open_t["entry_index"] != i:
            t = open_t
            stop_hit = bar["low"] <= t["stop"] if t["side"] == "long" else bar["high"] >= t["stop"]
            target_hit = bar["high"] >= t["target"] if t["side"] == "long" else bar["low"] <= t["target"]
            if stop_hit:
                gapped = bar["open"] <= t["stop"] if t["side"] == "long" else bar["open"] >= t["stop"]
                close_trade(t, bar["open"] if gapped else t["stop"], bar["time"], i, "sl")
            elif target_hit:
                gapped = bar["open"] >= t["target"] if t["side"] == "long" else bar["open"] <= t["target"]
                close_trade(t, bar["open"] if gapped else t["target"], bar["time"], i, "tp")
            elif hold > 0 and i - t["entry_index"] >= hold:
                close_trade(t, bar["close"], bar["time"], i, "time")

        # 3) Flat, nothing queued, past cooldown → read this bar's close.
        if open_t is None and pending is None and i >= cooldown_until and i < len(candles) - 1:
            window = candles[max(0, i + 1 - max(260, cfg["lookback"])): i + 1]
            pending = planner(window, cfg)

    return out


# ── the portfolio walk ───────────────────────────────────────────────────────

def simulate(fills, years, risk_pct, max_concurrent, margin_cap=True, max_leverage=3):
    """One shared compounding account. Verbatim behaviour of naunet's simulate().

    Each trade risks `risk_pct` of CURRENT equity; a trade is skipped when
    `max_concurrent` are already open. `margin_cap` applies the live
    fit_to_margin per-slot cap, which binds hardest on the tight-stop 1h leg.
    """
    def by_entry(fill):
        return fill.entry_time

    def by_exit(position):
        return position[0]

    opens = sorted(fills, key=by_entry)
    equity = float(START_BALANCE)
    peak, max_dd, open_count, taken, skipped = equity, 0.0, 0, 0, 0
    fees_paid = slippage_cost = funding_paid = 0.0
    pending: list[tuple[int, float, float]] = []   # (exit_time, risk_usd, r)

    def settle_until(time):
        nonlocal equity, peak, max_dd, open_count
        while pending and pending[0][0] <= time:
            _, risk_usd, r = pending.pop(0)
            equity += r * risk_usd
            open_count -= 1
            peak = max(peak, equity)
            if peak > 0:
                max_dd = max(max_dd, ((peak - equity) / peak) * 100)

    for f in opens:
        settle_until(f.entry_time)
        if open_count >= max_concurrent:
            skipped += 1
            continue
        full_risk = (equity * risk_pct * getattr(f, "risk_mul", 1)) / 100
        risk_usd = min(full_risk, (max_leverage * equity * f.stop_frac) / max_concurrent) \
            if (margin_cap and f.stop_frac > 0) else full_risk
        open_count += 1
        taken += 1
        fees_paid += risk_usd * f.fee_r
        slippage_cost += risk_usd * f.slippage_r
        funding_paid += risk_usd * f.funding_r
        pending.append((f.exit_time, risk_usd, f.r))
        pending.sort(key=by_exit)
        peak = max(peak, equity)
    settle_until(math.inf)

    cagr = (math.pow(max(0.0001, equity / START_BALANCE), 1 / years) - 1) * 100 if years > 0 else 0.0
    return {"cagr": cagr, "maxDD": max_dd, "taken": taken, "skipped": skipped,
            "finalEquity": equity, "feesPaid": fees_paid,
            "slippageCost": slippage_cost, "fundingPaid": funding_paid,
            "costModel": {"takerFeePctPerSide": FEE_PCT,
                          "slippagePctPerFill": SLIPPAGE_PCT,
                          "fundingPctPerHour": FUNDING_PCT_PER_HOUR}}


if __name__ == "__main__":
    print(json.dumps({"defaults": DEFAULTS, "min_bars": SWING_MIN_BARS}, indent=2))
