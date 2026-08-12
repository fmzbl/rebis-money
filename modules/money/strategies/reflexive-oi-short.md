NAME: oi-expansion-short
SIGNAL: if open_interest_change_1h > 2_stddev and funding_rate > 0.01% and price < sma_20 then short on close; exit when oi_change_1h < 0 or funding_rate drops below 0.005%
WHY: crowding in long leverage forces aggressive deleveraging; early shorting captures the forced selling pressure before it hits limit orders at a discount
FALSIFIER: finding that high oi_expansion events consistently lead to continuation of the trend rather than reversals