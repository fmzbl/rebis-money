NAME: hlp-cascade-fade
SIGNAL: On 1-minute OHLCV bars, compute rolling 20-bar stdev of bar returns and rolling 20-bar average volume. When a bar's |close/open - 1| > 3× that stdev AND its volume > 5× that average, enter at the bar's close in the direction opposite the bar's move; exit at the earlier of (a) price retracing 50% of the triggering bar's range, or (b) 15 bars elapsed.
WHY: Hyperliquid routes liquidations to a single HLP vault that must absorb the position and unwind it gradually against the venue's own thin order book, so liquidation cascades temporarily overshoot and mean-revert — a structural artifact of one shared liquidation backstop that doesn't arise on venues where liquidations clear against many independent market makers with deeper aggregate depth.
FALSIFIER: If, across a sample of qualifying cascade bars, the post-trigger price fails to retrace toward the pre-cascade level more often than chance (mean reversion return ≤ 0 net of fees/slippage), or continuation past the cascade bar dominates reversion, the mechanism does not hold.

---

# EXACT SPECIFICATION — hlp-cascade-fade

MANDATE: PAPER — every order simulated, nothing sent. Nothing in this document
authorises trading; `bin/execute.py` has no order path and this spec does not
add one.

Written against the fixed evaluator contract in `bin/strategy.py`
(`signal(bars, spec) -> -1 | 0 | 1`) and the cost/fill model in
`bin/backtest.py`. Every number below is a constant of the specification, not a
parameter to be searched.

## 0. Data

- Bars: 1-minute OHLCV, oldest first, keys `t,o,h,l,c,v`, from frozen snapshots
  produced by `python3 bin/fetch_data.py <COIN> 1m 5000` (Hyperliquid public
  candle snapshot; hash-verified by `load_dataset`, never re-fetched mid-experiment).
- Instruments (10, one snapshot each): BTC, ETH, SOL, HYPE, DOGE, XRP, AVAX,
  LINK, ARB, OP.
- Snapshot size: 5000 bars per instrument = 3.47 calendar days per instrument,
  34.7 instrument-days pooled. This is the binding sample constraint (§7).
- All ten snapshots must be fetched within the same 60-minute wall-clock window
  so the pooled sample covers one common period.
- Bar index notation: `k` is the index of a candidate trigger bar within the
  measurement window; `r_i = c_i/o_i − 1`; `R_k = h_k − l_k` in price units.

## 1. Trigger

Evaluated at the close of every completed bar `k`, using only bars `≤ k`.

- Lookback window: the 20 bars `k−20 … k−1`, **strictly excluding bar k**.
  (Including the trigger bar in its own dispersion window inflates σ by the very
  move being tested and suppresses the signal it is meant to detect.)
- `σ_k` = population standard deviation (divisor N = 20) of `r_{k−20} … r_{k−1}`.
- `V̄_k` = arithmetic mean of `v_{k−20} … v_{k−1}`.
- Bar `k` is a **trigger** iff all of:
  1. `k ≥ 20` (warm-up: the first 20 bars of a measurement window never fire),
  2. `σ_k > 0` and `V̄_k > 0`,
  3. `|r_k| > 3.0 × σ_k`,
  4. `v_k > 5.0 × V̄_k`,
  5. `R_k > 0`,
  6. no position is currently open (§4).
- Direction: `d = −sign(r_k)` → `+1` (long) when `r_k < 0`, `−1` (short) when
  `r_k > 0`. `r_k = 0` cannot trigger, by condition 3.

## 2. Entry

`signal` returns `d` at bar `k`. `bin/backtest.py` fills that decision at the
**open of bar k+1**. The idea says "enter at the bar's close"; the harness
deliberately does not permit a fill at a price the decision was made on, so the
specified fill is `o_{k+1}` — one minute later. This is a specification choice
forced by the no-lookahead rule, not an approximation the coder may revisit.

## 3. Exits

Three conditions, all evaluated on **completed bars** `j > k` using that bar's
high/low, all filled at the **open of bar j+1**:

- (a) **Retrace target** `T` — 50% of the trigger bar's range:
  - long: `T = l_k + 0.50 × R_k`; hit when `h_j ≥ T`
  - short: `T = h_k − 0.50 × R_k`; hit when `l_j ≤ T`
- (b) **Stop** `S` — adverse extension of 1.00 × the trigger bar's range beyond
  the trigger bar's extreme:
  - long: `S = l_k − 1.00 × R_k`; hit when `l_j ≤ S`
  - short: `S = h_k + 1.00 × R_k`; hit when `h_j ≥ S`
- (c) **Time exit** — at bar `j = k + 15`, unconditionally.

Precedence: if bars `j` satisfies both (a) and (b), assume **(b) fills** —
intrabar sequence is unobservable in OHLCV and the worst case is the honest one.

Maximum holding period: exposure runs from the fill at `o_{k+1}` to at most the
fill at `o_{k+16}` — **15 one-minute bars, 15 minutes**.

`signal` returns `0` from the exit bar onward until the next trigger. There is
no cooldown: bar `j+1` is eligible to trigger. (Re-triggering is naturally
suppressed anyway, because the cascade bar is inside the next 20-bar σ window.)

## 4. Position sizing

The idea states no sizing rule. Specified here, from the ceilings in
`modules/money/risk.rebis`:

- One position at a time per instrument (the evaluator's `-1|0|1` contract).
- Notional per position = **10% of account equity** (`r-max-position-fraction`
  = 1/10), computed from equity at the moment of entry, held constant for the
  life of the trade. No volatility scaling, no pyramiding, no scaling out.
- Maximum concurrent positions across instruments: **10** → maximum gross
  exposure 1.00× equity, inside the 3× `r-max-leverage` ceiling. If an 11th
  instrument triggers while 10 positions are open, that trigger is skipped and
  logged; it is not queued.
- `bin/backtest.py` measures per-bar returns on unit notional. Deployed
  per-position return = 0.10 × the measured series. Portfolio equity effects of
  concurrency are not modelled by the single-instrument backtester; the pooled
  measurement in §6 is per-trade, not a portfolio equity curve.

## 5. Costs

Taken from `bin/backtest.py` as-is: taker 4.5 bp per side, slippage 0.5 bp per
side, funding 0.1 bp per bar held. Round trip at the 15-bar maximum:
`2 × (4.5 + 0.5) + 15 × 0.1 = 11.5 bp`. **A trade must clear 0.115% to break
even**, and the pooled mean must clear it after every trade is counted.

Required sensitivity run: repeat the whole measurement with `SLIPPAGE = 0.0005`
(5 bp), since 0.5 bp is optimistic for a fill placed into the book a cascade has
just emptied. Round-trip cost at 5 bp slippage is 20.5 bp. A result that
survives at 0.5 bp and dies at 5 bp is a fill-quality artifact, not the
mechanism.

## 6. Measurement protocol

- Per instrument: `--window train --split 70` and `--window test --split 70`.
  The 30% tail of each snapshot is the holdout.
- **No parameter in this spec is fitted.** Every threshold (20, 3.0, 5.0, 0.50,
  1.00, 15) is fixed a priori, so the split exists only to keep the holdout
  clean for whatever a later node does. Per `modules/money/cycle.rebis`, the
  holdout is never optimised against; if a later node searches these constants,
  it searches on train only.
- Pool trades across all ten instruments for the falsifier test. Report per
  instrument as well; a result carried by one instrument is not the venue-wide
  structural mechanism the WHY claims.

## 7. Falsifier, operationalised

The mechanism is **rejected** unless all three hold on the pooled **holdout**
trades:

1. `n ≥ 30` holdout trades (and `n ≥ 100` pooled in-sample). Below either
   count the measurement is meaningless — report it as meaningless and select
   nothing. Do not widen the thresholds to manufacture triggers; that is fitting
   the trigger to the sample.
2. Pooled mean net return per trade > 0 with one-sided t-statistic ≥ 2.0.
3. Count of trades exiting on the retrace target (a) > count exiting on the
   stop (b). Continuation dominating reversion falsifies the mechanism even if
   the mean is positive.

Additionally report, without any of them gating the decision: median trade
return, target-hit / stop-hit / time-exit shares, mean time-to-target in bars,
and the same three numbers computed on the 5 bp slippage run.

## 8. Parameter block

```json
{
  "name": "hlp-cascade-fade",
  "interval": "1m",
  "lookback": 20,
  "sigma_mult": 3.0,
  "volume_mult": 5.0,
  "sigma_ddof": 0,
  "return_def": "close_over_open",
  "window_excludes_trigger": true,
  "retrace_frac": 0.50,
  "stop_range_mult": 1.00,
  "max_hold_bars": 15,
  "stop_wins_ties": true,
  "size_equity_frac": 0.10,
  "max_concurrent": 10,
  "cooldown_bars": 0
}
```

## 9. What the idea did not say, and what was decided here

These six were absent or unimplementable as written. They are specified above so
that the backtest measures this document rather than a coder's guess; each is a
decision to argue with, not a detail to discover in the code.

1. **Position sizing** — absent from the idea. Set to 10% of equity per position,
   max 10 concurrent, from `risk.rebis` ceilings.
2. **Stop** — absent from the idea. Set to 1.00 × trigger-bar range adverse
   extension. Sized in the signal's own unit so it means the same thing across
   instruments and volatility regimes: it fires exactly when the cascade extended
   another full leg, i.e. when the reversion premise failed for that instance.
3. **Fill timing** — idea says enter at the trigger bar's close; the harness
   forbids it. Fills are next-bar opens throughout, entry and exit.
4. **Intrabar precedence** — unobservable in OHLCV; stop assumed to fill first.
5. **Return and dispersion definitions** — `c/o − 1` for both the trigger
   magnitude and the σ window (like compared with like), population stdev,
   window excluding the trigger bar.
6. **Universe, sample size, and the rejection thresholds** — the idea's "a
   sample of qualifying cascade bars" carries no number. Set to 10 instruments
   × 5000 bars, with hard minimums of 30 holdout and 100 in-sample trades.

## 10. The one thing to watch

5000 bars is the per-snapshot ceiling in `bin/fetch_data.py`, so the pooled
sample is 34.7 instrument-days. A joint 3σ-and-5×-volume filter on 1-minute bars
is rare by construction, and the holdout is 30% of that. The `n ≥ 30` gate in
§7.1 is the condition most likely to fail, and failing it is a legitimate
outcome: it means this idea cannot be tested on the data this system can hold,
not that the thresholds should be loosened until it can.
