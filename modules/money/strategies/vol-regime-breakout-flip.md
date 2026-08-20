# vol-regime-breakout-flip

MANDATE: PAPER — every order simulated, nothing sent. This document authorises
no trading and adds no order path. `bin/execute.py` has no order path and this
spec does not add one.

Angle: volatility regime — the same signal behaves differently in calm and in
panic. Distinct from hlp-cascade-fade (fades a single cascade bar),
liquidation-momentum (rides forced flow), and oi-expansion-short (OI/funding
crowding): this one classifies the vol regime from OHLCV bars and FLIPS the
direction of a range-break signal on it. Evaluable from OHLCV bars alone.

NAME: vol-regime-breakout-flip
SIGNAL: On 1h OHLCV bars. VR = stdev(log-returns, last 12 bars) / stdev(log-returns, last 48 bars), both computed on closes excluding the current bar. BREAK = current close > max(high of prior 24 bars) (up-break) or current close < min(low of prior 24 bars) (down-break). If VR >= 1.5 (panic) enter at the close OPPOSITE the break; if VR <= 1.0 (calm) enter at the close WITH the break; if 1.0 < VR < 1.5 stay flat. Exit at the earlier of (a) 8 bars elapsed, or (b) price crossing back through the entry bar's open.
WHY: A range break is information that continues in a calm, trending regime but is a stop-cluster / liquidation flush that the market must reprice back in a panic regime, so the regime selects which side of the trade is the forced, discount-paying one.
FALSIFIER: Conditioning on the VR regime, the post-break continuation-vs-reversion split is statistically indistinguishable between the calm and panic groups — i.e. the breakout behaves the same in both regimes and the flip has no mechanism.

## Evaluator mapping (bin/strategy.py contract: signal(bars, spec) -> -1|0|1)

- `bars`: oldest-first 1h OHLCV dicts, keys `t,o,h,l,c,v`. Read only `bars`.
- Warm-up: need >= 48 bars before VR is defined; need >= 24 bars for the break
  range. First tradable bar is index 48.
- `logret_i = ln(c_i / c_{i-1})`.
- `VR_k = std(logret_{k-12}..logret_{k-1}) / std(logret_{k-48}..logret_{k-1})`
  (population std, divisor N). Guard: denominator > 0 else flat.
- `up_break_k = c_k > max(h_{k-24}..h_{k-1})`; `down_break_k = c_k < min(l_{k-24}..l_{k-1})`.
- Position to hold after bar k:
  - panic (VR>=1.5): up_break -> -1, down_break -> +1, else 0
  - calm  (VR<=1.0): up_break -> +1, down_break -> -1, else 0
  - mid   (1.0<VR<1.5): 0
- Exit is time/stop based (8 bars or cross of entry open); the evaluator's
  flat/flip on the next qualifying bar plus the cost model in `bin/backtest.py`
  approximates it — the spec's exit is the ground truth for the paper run.

Constants are fixed by this spec, not searched: 12, 48, 24, 1.5, 1.0, 8.