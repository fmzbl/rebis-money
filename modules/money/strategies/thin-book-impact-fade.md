# thin-book-impact-fade

MANDATE: PAPER — every order simulated, nothing sent. This document authorises
no trading and adds no order path. `bin/execute.py` has no order path and this
spec does not add one.

Angle: market microstructure — the order book, the spread, and what happens
around liquidations. Distinct from hlp-cascade-fade (fades a HIGH-volume
extreme bar), liquidation-momentum (RIDES a high-volume break), and
vol-regime-breakout-flip (flips a range-break on the vol regime): this one
fades a move that prints on BELOW-average flow — a thin-book impact overshoot,
not a liquidation cascade. Evaluable from OHLCV bars alone.

NAME: thin-book-impact-fade
SIGNAL: On 1-minute OHLCV bars (keys t,o,h,l,c,v, oldest first). For bar k with k >= 60, over the prior 60 bars (k-60 .. k-1) compute V_bar = mean(v) and m_bar = mean(|c-o|/o). Bar k is a trigger iff (1) body_k = |c_k-o_k|/o_k > 3*m_bar, (2) v_k < 0.5*V_bar (the move printed on below-average flow — a thin-book push, not a liquidation cascade), and (3) no position is open. Direction = opposite the bar's body (long if c_k < o_k, short if c_k > o_k). Enter at the open of bar k+1 with fixed notional = 1% of equity. Exit at the earlier of (a) price retracing 50% of bar k's body from entry, or (b) 10 bars elapsed.
WHY: A price move that prints on below-average flow means the order book was thin, so one transient taker order pushed price past fair and is now finished — the makers who absorbed that order are left holding inventory at an unfilled price and re-quote to flatten, which is exactly what pulls price back, so they are the side selling you the reversion and they are willing because their alternative is a skewed book.
FALSIFIER: If, across all qualifying trigger bars, the post-entry price continues in the trigger bar's direction at least as often as it retraces 50% (i.e., the low-flow move is genuine information / a real repricing rather than a liquidity artifact), the mechanism does not hold.

## Evaluator mapping (bin/strategy.py contract: signal(bars, spec) -> -1|0|1)

- `bars`: oldest-first 1m OHLCV dicts, keys `t,o,h,l,c,v`. Read only `bars`.
- Warm-up: need >= 60 bars before the lookback is defined. First tradable bar
  is index 60.
- Per bar k (k >= 60), over the prior 60 bars i in [k-60, k-1]:
  - `V_bar_k = mean(v_i)`
  - `m_bar_k = mean(|c_i - o_i| / o_i)`
- `body_k = |c_k - o_k| / o_k`.
- Trigger iff `body_k > 3*m_bar_k` AND `v_k < 0.5*V_bar_k` AND no open position.
  Guards: `V_bar_k > 0`, `m_bar_k > 0`, `o_k > 0`.
- Position to hold after bar k:
  - trigger with `c_k < o_k` -> +1 (long)
  - trigger with `c_k > o_k` -> -1 (short)
  - else 0
- Entry fills at `o_{k+1}` (no-lookahead: never fill at the decision bar's
  close). Sizing is fixed notional = 1% of equity per trade (this is the
  position-sizing rule the previous candidate omitted and was blocked for).
- Exit is retrace-or-timeout (50% of bar k's body, or 10 bars); the evaluator's
  flat/flip on the next qualifying bar plus the cost model in `bin/backtest.py`
  approximates it — the spec's exit is the ground truth for the paper run.

Constants are fixed by this spec, not searched: 60 (lookback), 3 (body
multiple), 0.5 (volume cap), 50% (retrace), 10 (max bars), 1% (notional).