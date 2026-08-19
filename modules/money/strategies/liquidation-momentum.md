# liquidation-momentum

MANDATE: PAPER — every order simulated, nothing sent. This document authorises
no trading and adds no order path.

Angle: reflexive positioning — crowding, open interest, and what forced sellers
must do. Distinct from hlp-cascade-fade (which fades the cascade) and
oi-expansion-short (which keys off OI/funding): this rides the forced flow and
is evaluable from OHLCV bars alone.

NAME: liquidation-momentum
SIGNAL: On 1h bars. CROWD (prior 24 bars): close > open of the 24-bar window AND sum(volume of last 12 bars) > sum(volume of first 12 bars). IGNITION (current bar): close < min(low of prior 24 bars) AND volume >= 2.0 x mean(volume of prior 24 bars). Enter SHORT at the ignition bar's close. EXIT the short at the first of: (a) a bar whose high >= the ignition bar's high (forced flow exhausted / cascade failed), or (b) 12 bars after entry.
WHY: A leveraged long's liquidation is a hard, non-discretionary sell that must hit the book, so once price breaks the crowded-long stop cluster the forced selling is self-reinforcing and runs until that cohort is flushed — the other side is willing to sell at a discount because their alternative is total loss of margin, not a better price.
FALSIFIER: If, across qualifying ignition bars, the post-trigger price reclaims the prior 24-bar range high at least as often as it continues down (i.e., the break is a stop-hunt that reverses rather than a forced-flow cascade), the mechanism does not hold.