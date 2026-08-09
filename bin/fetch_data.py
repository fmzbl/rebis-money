#!/usr/bin/env python3
"""Fetch and freeze one public Hyperliquid candle snapshot for paper research.

Usage: python3 bin/fetch_data.py BTC 1h 1000

The resulting JSON contains its SHA-256. Backtests never call the network: all
candidates in an experiment read this exact immutable snapshot.
"""
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import hyperliquid


def main(argv):
    coin = argv[0] if len(argv) > 0 else "BTC"
    interval = argv[1] if len(argv) > 1 else "1h"
    count = int(argv[2]) if len(argv) > 2 else 1000
    if not 1 <= count <= 5000:
        raise SystemExit("count must be between 1 and 5000")
    bars = hyperliquid.candles(coin, interval, count)
    canonical = json.dumps(bars, sort_keys=True, separators=(",", ":")).encode()
    payload = {
        "schema": 1,
        "coin": coin,
        "interval": interval,
        "bars": bars,
        "sha256": hashlib.sha256(canonical).hexdigest(),
    }
    target = Path("state/datasets") / f"{coin}_{interval}_{payload['sha256'][:12]}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2) + "\n")
    print(target)


if __name__ == "__main__":
    main(sys.argv[1:])
